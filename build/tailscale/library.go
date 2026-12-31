// Command library is Tailscale's tsnet as a C library, which the tailscale
// package's Python program loads. It joins the machine to a Tailscale network
// from inside one program, and passes each connection from that network to the
// front, unread: they arrive encrypted for the front, and leave the same.
//
// The program beside it decides what to say to the system. This file holds
// what only Go can do: Tailscale's client, its identity in memory, the hosts
// it may ask for, and the bytes that pass.
//
// Every function that answers text answers a string that ts_free frees.
package main

/*
#include <stdlib.h>
*/
import "C"

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"net/netip"
	"net/url"
	"runtime/debug"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"

	"tailscale.com/client/local"
	"tailscale.com/ipn"
	"tailscale.com/ipn/ipnstate"
	"tailscale.com/net/netmon"
	"tailscale.com/net/tshttpproxy"
	"tailscale.com/tsconst"
	"tailscale.com/tsnet"
)

const (
	// atOnce is how many connections from the network are passed at once. The
	// front's path takes as many.
	atOnce = 128
	// memory is where Go starts to give memory back sooner. The program may
	// use 256 MiB.
	memory = 160 << 20
)

// A given is what the program starts the library with.
type given struct {
	// Identity is what State.Identity last held, nil for a new machine.
	Identity map[ipn.StateKey][]byte `json:"identity"`
	Name     string                  `json:"name"`
	Folder   string                  `json:"folder"`
	Front    string                  `json:"front"`
	Proxy    string                  `json:"proxy"`
	// Reaches is wayIn.reaches of the package's manifest.
	Reaches []host `json:"reaches"`
}

// A host is one entry of wayIn.reaches: a name, or the start of one name under
// a domain.
type host struct {
	name, under, starts string
}

func (h *host) UnmarshalJSON(b []byte) error {
	if json.Unmarshal(b, &h.name) == nil {
		return nil
	}
	var o struct{ Under, StartsWith string }
	if err := json.Unmarshal(b, &o); err != nil {
		return err
	}
	if o.Under == "" || o.StartsWith == "" {
		return errors.New("an entry of reaches names no host")
	}
	h.under, h.starts = o.Under, o.StartsWith
	return nil
}

func (h host) allows(name string) bool {
	if h.name != "" {
		return name == h.name
	}
	word, ok := strings.CutSuffix(name, "."+h.under)
	return ok && !strings.Contains(word, ".") && strings.HasPrefix(word, h.starts)
}

// store keeps the machine's identity in memory alone. It isn't tsnet's own
// memory store, which a machine that stays in the network is refused.
type store struct {
	mu      sync.Mutex
	m       map[ipn.StateKey][]byte
	changed bool
}

func (s *store) ReadState(k ipn.StateKey) ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	b, ok := s.m[k]
	if !ok {
		return nil, ipn.ErrStateNotExist
	}
	return bytes.Clone(b), nil
}

func (s *store) WriteState(k ipn.StateKey, b []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if was, ok := s.m[k]; ok && bytes.Equal(was, b) {
		return nil
	}
	s.m[k], s.changed = bytes.Clone(b), true
	return nil
}

// take is the whole identity when it changed since the last take, or nil.
func (s *store) take() map[ipn.StateKey][]byte {
	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.changed {
		return nil
	}
	s.changed = false
	all := make(map[ipn.StateKey][]byte, len(s.m))
	for k, v := range s.m {
		all[k] = bytes.Clone(v)
	}
	return all
}

// The one machine a process is.
var (
	kept   = &store{m: map[ipn.StateKey][]byte{}}
	server *tsnet.Server
	client *local.Client
	front  string
	// relayless is that the client says it has no connection to its relay. It
	// says so once that has lasted 10 seconds, and calls itself running still.
	relayless atomic.Bool
	// strange is that the client asked for a host the package doesn't reach,
	// which was refused here.
	strange struct {
		sync.Mutex
		asked bool
	}
)

// proxied answers the proxy for a request of the client's, and refuses a host
// that the package doesn't declare before the system hears of it: the system
// stops a program for good that asks for one, and a network may name relays of
// its own.
func proxied(proxy *url.URL, reaches []host) func(*url.URL) (*url.URL, error) {
	return func(to *url.URL) (*url.URL, error) {
		if to.Scheme == "https" && (to.Port() == "" || to.Port() == "443") {
			for _, h := range reaches {
				if h.allows(to.Hostname()) {
					return proxy, nil
				}
			}
			strange.Lock()
			strange.asked = true
			strange.Unlock()
		}
		return nil, errors.New("not a host this extension reaches")
	}
}

func start(g given) error {
	debug.SetMemoryLimit(memory)
	log.SetOutput(io.Discard)
	proxy, err := url.Parse(g.Proxy)
	if err != nil || proxy.Host == "" {
		return errors.New("no proxy")
	}
	if err := tshttpproxy.SetProxyFunc(proxied(proxy, g.Reaches)); err != nil {
		return err
	}
	if g.Identity != nil {
		kept.m = g.Identity
	}
	front = g.Front
	// The program's view has a loopback alone, which the client reads as being
	// offline. The proxy is there, so say that the machine is online.
	netmon.RegisterInterfaceGetter(func() ([]netmon.Interface, error) {
		return []netmon.Interface{{
			Interface: &net.Interface{Index: 1, MTU: 1500, Name: "proxy", Flags: net.FlagUp | net.FlagRunning},
			AltAddrs:  []net.Addr{&net.IPNet{IP: net.IPv4(192, 0, 2, 1).To4(), Mask: net.CIDRMask(24, 32)}},
		}}, nil
	})
	silent := func(string, ...any) {}
	server = &tsnet.Server{Store: kept, Hostname: g.Name, Dir: g.Folder, UserLogf: silent, Logf: silent}
	if err := server.Start(); err != nil {
		return err
	}
	if client, err = server.LocalClient(); err != nil {
		return err
	}
	// The front's port alone. Nothing else of the machine answers the network.
	door, err := server.Listen("tcp", ":443")
	if err != nil {
		return err
	}
	go take(door)
	go listen()
	return nil
}

// listen keeps relayless current, from what the client says of its health.
func listen() {
	for ; ; time.Sleep(time.Second) {
		watcher, err := client.WatchIPNBus(context.Background(), ipn.NotifyInitialHealthState)
		if err != nil {
			continue
		}
		for {
			said, err := watcher.Next()
			if err != nil {
				break
			}
			if said.Health != nil {
				_, none := said.Health.Warnings[tsconst.HealthWarnableNoDERPHome]
				_, lost := said.Health.Warnings[tsconst.HealthWarnableNoDERPConnection]
				relayless.Store(none || lost)
			}
		}
		watcher.Close()
	}
}

func take(door net.Listener) {
	places := make(chan struct{}, atOnce)
	for {
		c, err := door.Accept()
		if err != nil {
			return
		}
		select {
		case places <- struct{}{}:
			go func() {
				defer func() { <-places }()
				pass(c)
			}()
		default:
			c.Close()
		}
	}
}

// toFront opens a connection to the front. While many come at once, the
// front's queue can be full, which the kernel says at once in place of waiting.
func toFront() (net.Conn, error) {
	until := time.Now().Add(30 * time.Second)
	for {
		c, err := net.DialTimeout("unix", front, time.Until(until))
		if !errors.Is(err, syscall.EAGAIN) || time.Until(until) < time.Second {
			return c, err
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// pass hands one connection to the front, as it came. Neither way is ended for
// being idle.
func pass(outside net.Conn) {
	defer outside.Close()
	inside, err := toFront()
	if err != nil {
		return
	}
	defer inside.Close()
	var both sync.WaitGroup
	one := func(to, from net.Conn) {
		_, err := io.Copy(to, from)
		half, ok := to.(interface{ CloseWrite() error })
		if err != nil || !ok || half.CloseWrite() != nil {
			to.Close()
			from.Close()
		}
	}
	both.Go(func() { one(inside, outside) })
	both.Go(func() { one(outside, inside) })
	both.Wait()
}

// A state is what the program reads of the client.
type state struct {
	// State is the client's own word (ipn.State).
	State string `json:"state"`
	// Page is where an administrator signs the machine in, "" for none.
	Page    string `json:"page"`
	Address string `json:"address"`
	// Name is the machine's whole name in the network, and Certified the one
	// a certificate can be had for now, "" while the network gives none.
	Name      string `json:"name"`
	Certified string `json:"certified"`
	// Ends is when the sign-in ends, "" when it doesn't.
	Ends string `json:"ends"`
	// Online is that the client is connected to Tailscale.
	Online bool `json:"online"`
	// Relayed is that the machine is connected to the relay that others reach
	// it by, and Strange that a relay or another host was refused, since the
	// package doesn't reach it.
	Relayed bool `json:"relayed"`
	Strange bool `json:"strange"`
}

func look(ctx context.Context) (state, error) {
	s, err := client.StatusWithoutPeers(ctx)
	if err != nil {
		return state{}, err
	}
	return read(s), nil
}

func read(s *ipnstate.Status) state {
	o := state{State: s.BackendState, Page: s.AuthURL}
	if len(s.CertDomains) > 0 {
		o.Certified = strings.TrimSuffix(s.CertDomains[0], ".")
	}
	if s.Self != nil {
		o.Name = strings.TrimSuffix(s.Self.DNSName, ".")
		o.Online, o.Relayed = s.Self.Online, s.Self.Relay != "" && !relayless.Load()
		if s.Self.KeyExpiry != nil && !s.Self.KeyExpiry.IsZero() {
			o.Ends = s.Self.KeyExpiry.UTC().Format(time.RFC3339)
		}
		o.Address = address(s.Self.TailscaleIPs)
	}
	strange.Lock()
	o.Strange = strange.asked
	strange.Unlock()
	return o
}

// address is the one to say: the IPv4 one, which a person can read.
func address(all []netip.Addr) string {
	for _, a := range all {
		if a.Is4() {
			return a.String()
		}
	}
	if len(all) > 0 {
		return all[0].String()
	}
	return ""
}

func text(s string) *C.char { return C.CString(s) }

func said(err error) *C.char {
	if err == nil {
		return text("")
	}
	return text("failed")
}

// ts_start begins to join the network, and answers "" once it has begun. It
// is called once.
//
//export ts_start
func ts_start(config *C.char) *C.char {
	var g given
	if err := json.Unmarshal([]byte(C.GoString(config)), &g); err != nil {
		return said(err)
	}
	return said(start(g))
}

// ts_state answers the client's state as JSON, or "" when the client doesn't
// answer.
//
//export ts_state
func ts_state() *C.char {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	o, err := look(ctx)
	if err != nil {
		return text("")
	}
	b, err := json.Marshal(o)
	if err != nil {
		return text("")
	}
	return text(string(b))
}

// ts_identity answers the machine's identity as JSON when it changed since it
// was last asked for, and "" when it didn't. It is a secret.
//
//export ts_identity
func ts_identity() *C.char {
	all := kept.take()
	if all == nil {
		return text("")
	}
	b, err := json.Marshal(all)
	if err != nil {
		return text("")
	}
	return text(string(b))
}

// ts_sign_in asks Tailscale for a page to sign the machine in at, which comes
// in the state. A machine that is connected stays connected.
//
//export ts_sign_in
func ts_sign_in() *C.char {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	return said(client.StartLoginInteractive(ctx))
}

// ts_publish publishes answer under the machine's own name, for the
// certificate authority to find. It answers "", or why it couldn't, by one of
// the SDK's codes.
//
//export ts_publish
func ts_publish(answer *C.char) *C.char {
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()
	return text(publish(ctx, C.GoString(answer)))
}

func publish(ctx context.Context, answer string) string {
	o, err := look(ctx)
	switch {
	case err != nil:
		return "failed"
	case !o.Online:
		return "unreachable"
	case o.Certified == "":
		// Certificates are off at Tailscale, which would say no.
		return "refused"
	}
	err = client.SetDNS(ctx, "_acme-challenge."+o.Certified, answer)
	switch {
	case err == nil:
		return ""
	case strings.Contains(err.Error(), "set-dns response:"):
		// Tailscale answered, and not with a yes.
		return "refused"
	}
	return "unreachable"
}

// ts_sign_out removes the machine from the network. It answers "", or
// "unreachable" when Tailscale didn't say that it did.
//
//export ts_sign_out
func ts_sign_out() *C.char {
	ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
	defer cancel()
	if err := client.Logout(ctx); err != nil {
		return text("unreachable")
	}
	return text("")
}

//export ts_free
func ts_free(p *C.char) { C.free(unsafe.Pointer(p)) }

func main() {}
