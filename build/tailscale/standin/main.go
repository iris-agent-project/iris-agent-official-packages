// Command standin is a Tailscale network that doesn't exist, for the tests of
// the tailscale package: its control server and two relays, behind the proxy
// that the package's program reaches them by, and a phone in the network.
//
// It's made of Tailscale's own code: the control server that its tests use,
// its relay, and its client for the phone. It reaches nothing outside this
// machine. The hosts have a certificate of the stand-in's own authority, whose
// file it names first, for the program's SSL_CERT_FILE.
//
// It reads a command a line, as JSON, and answers each with a line of JSON.
package main

import (
	"bufio"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"log"
	"math/big"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"time"

	"tailscale.com/derp/derpserver"
	"tailscale.com/ipn/store/mem"
	"tailscale.com/net/netmon"
	"tailscale.com/net/tshttpproxy"
	"tailscale.com/tailcfg"
	"tailscale.com/tsnet"
	"tailscale.com/tstest/integration/testcontrol"
	"tailscale.com/types/key"
)

const (
	control = "controlplane.tailscale.com"
	domain  = "tail0a1b2c.ts.net"
	machine = "my-agent"
)

var relays = []string{"derp1.tailscale.com", "derp2.tailscale.com"}

type command struct {
	Do      string `json:"do"`
	Page    string `json:"page"`
	On      bool   `json:"on"`
	Seconds int    `json:"seconds"`
	Address string `json:"address"`
	Bytes   int    `json:"bytes"`
	AtOnce  int    `json:"at_once"`
}

type standin struct {
	folder  string
	control *testcontrol.Server
	answers map[string]string // host to the address that answers for it

	mu        sync.Mutex
	asked     []string
	down      bool
	open      map[net.Conn]bool
	removed   bool
	published []string
	phone     *tsnet.Server
	// current is the machine's key when its end was set.
	current key.NodePublic
}

func main() {
	log.SetOutput(io.Discard)
	s, err := begin(os.Args[1])
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	out := json.NewEncoder(os.Stdout)
	in := bufio.NewScanner(os.Stdin)
	for in.Scan() {
		var c command
		answer := map[string]any{}
		if err := json.Unmarshal(in.Bytes(), &c); err != nil {
			answer["error"] = err.Error()
		} else if got, err := s.do(c); err != nil {
			answer["error"] = err.Error()
		} else if got != nil {
			answer["is"] = got
		}
		out.Encode(answer)
	}
}

func begin(folder string) (*standin, error) {
	s := &standin{folder: folder, open: map[net.Conn]bool{}, answers: map[string]string{}}
	certificate, authority, err := certificates()
	if err != nil {
		return nil, err
	}
	file := filepath.Join(folder, "authority.pem")
	if err := os.WriteFile(file, authority, 0o600); err != nil {
		return nil, err
	}
	os.Setenv("SSL_CERT_FILE", file)
	s.control = &testcontrol.Server{
		Logf:            func(string, ...any) {},
		DERPMap:         ownMap(),
		RequireAuth:     true,
		ExplicitBaseURL: "https://login.tailscale.com",
		DNSConfig:       &tailcfg.DNSConfig{Proxied: true},
		OnSetDNS: func(r *tailcfg.SetDNSRequest) error {
			s.mu.Lock()
			defer s.mu.Unlock()
			s.published = append(s.published, r.Name+" "+r.Type+" "+r.Value)
			return nil
		},
		MaybeRejectRequest: func(r *http.Request) (int, string, string) {
			s.mu.Lock()
			defer s.mu.Unlock()
			if s.removed && strings.HasPrefix(r.URL.Path, "/machine/map") {
				return http.StatusNotFound, "", "node not found"
			}
			return 0, "", ""
		},
	}
	at, err := serve(certificate, s.control)
	if err != nil {
		return nil, err
	}
	s.answers[control] = at
	for _, host := range relays {
		relay := derpserver.New(key.NewNode(), func(string, ...any) {})
		if s.answers[host], err = serve(certificate, derpserver.Handler(relay)); err != nil {
			return nil, err
		}
	}
	proxy, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	go func() {
		for {
			c, err := proxy.Accept()
			if err != nil {
				return
			}
			go s.proxied(c)
		}
	}()
	where := &url.URL{Scheme: "http", Host: proxy.Addr().String()}
	// The phone's way out, which is the same.
	if err := tshttpproxy.SetProxyFunc(func(to *url.URL) (*url.URL, error) {
		if to.Scheme != "https" {
			return nil, errors.New("only by the proxy")
		}
		return where, nil
	}); err != nil {
		return nil, err
	}
	return s, json.NewEncoder(os.Stdout).Encode(map[string]string{"proxy": where.String(), "authority": file})
}

func ownMap(hosts ...string) *tailcfg.DERPMap {
	if len(hosts) == 0 {
		hosts = relays
	}
	m := &tailcfg.DERPMap{Regions: map[tailcfg.DERPRegionID]*tailcfg.DERPRegion{}}
	for i, host := range hosts {
		id := tailcfg.DERPRegionID(i + 1)
		m.Regions[id] = &tailcfg.DERPRegion{RegionID: id, RegionCode: fmt.Sprintf("r%d", id), RegionName: host,
			Nodes: []*tailcfg.DERPNode{{Name: fmt.Sprintf("%da", id), RegionID: id, HostName: host, STUNPort: -1}}}
	}
	return m
}

func serve(certificate tls.Certificate, h http.Handler) (string, error) {
	l, err := tls.Listen("tcp", "127.0.0.1:0", &tls.Config{Certificates: []tls.Certificate{certificate}})
	if err != nil {
		return "", err
	}
	go (&http.Server{Handler: h, ErrorLog: log.Default()}).Serve(l)
	return l.Addr().String(), nil
}

func certificates() (tls.Certificate, []byte, error) {
	none := tls.Certificate{}
	caKey, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return none, nil, err
	}
	ca := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "The stand-in"},
		NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(24 * time.Hour), IsCA: true,
		BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign}
	caDER, err := x509.CreateCertificate(rand.Reader, ca, ca, caKey.Public(), caKey)
	if err != nil {
		return none, nil, err
	}
	leafKey, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return none, nil, err
	}
	leaf := &x509.Certificate{SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "*.tailscale.com"},
		NotBefore: ca.NotBefore, NotAfter: ca.NotAfter, DNSNames: []string{"*.tailscale.com"},
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}}
	leafDER, err := x509.CreateCertificate(rand.Reader, leaf, ca, leafKey.Public(), caKey)
	if err != nil {
		return none, nil, err
	}
	return tls.Certificate{Certificate: [][]byte{leafDER}, PrivateKey: leafKey},
		pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: caDER}), nil
}

// proxied is one connection to the proxy: a tunnel to a host of the network's.
func (s *standin) proxied(c net.Conn) {
	defer c.Close()
	in := bufio.NewReader(c)
	r, err := http.ReadRequest(in)
	if err != nil {
		return
	}
	asked := r.Method + " " + r.Host
	host, port, _ := net.SplitHostPort(r.Host)
	s.mu.Lock()
	if !slices.Contains(s.asked, asked) {
		s.asked = append(s.asked, asked)
	}
	at, known := s.answers[host]
	down := s.down
	s.mu.Unlock()
	switch {
	case r.Method != http.MethodConnect || port != "443" || !known:
		io.WriteString(c, "HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
		return
	case down:
		io.WriteString(c, "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
		return
	}
	to, err := net.Dial("tcp", at)
	if err != nil {
		return
	}
	defer to.Close()
	s.mu.Lock()
	s.open[c], s.open[to] = true, true
	s.mu.Unlock()
	io.WriteString(c, "HTTP/1.1 200 OK\r\n\r\n")
	done := make(chan struct{}, 2)
	go func() { io.Copy(to, in); done <- struct{}{} }()
	go func() { io.Copy(c, to); done <- struct{}{} }()
	<-done
	s.mu.Lock()
	delete(s.open, c)
	delete(s.open, to)
	s.mu.Unlock()
}

// node is the machine's entry in the network.
func (s *standin) node() (*tailcfg.Node, error) {
	var found *tailcfg.Node
	for _, n := range s.control.AllNodes() {
		if n.Hostinfo.Hostname() == machine {
			found = n
		}
	}
	if found == nil {
		return nil, errors.New("the machine isn't in the network")
	}
	return found, nil
}

func (s *standin) do(c command) (any, error) {
	switch c.Do {
	case "sign-in":
		s.mu.Lock()
		s.removed = false
		s.mu.Unlock()
		// A new sign-in has no end, whatever the last one had.
		for _, n := range s.control.AllNodes() {
			if n.Hostinfo.Hostname() == machine {
				n.KeyExpiry = time.Time{}
				s.control.UpdateNode(n)
			}
		}
		if !s.control.CompleteAuth(c.Page) {
			return nil, errors.New("no such page")
		}
		return nil, nil
	case "asks-approval":
		s.control.RequireMachineAuth = c.On
		return nil, nil
	case "approve":
		n, err := s.node()
		if err != nil {
			return nil, err
		}
		if !s.control.CompleteDeviceApproval("", "/admin", &n.Key) {
			return nil, errors.New("not approved")
		}
		return nil, nil
	case "ends":
		n, err := s.node()
		if err != nil {
			return nil, err
		}
		s.current = n.Key
		n.KeyExpiry = time.Now().Add(time.Duration(c.Seconds) * time.Second).UTC().Truncate(time.Second)
		s.control.UpdateNode(n)
		return n.KeyExpiry.Format(time.RFC3339), nil
	case "names":
		n, err := s.node()
		if err != nil {
			return nil, err
		}
		n.Name = machine + "." + domain + "."
		d := &tailcfg.DNSConfig{Proxied: true}
		if c.On {
			d.CertDomains = []string{machine + "." + domain}
		}
		s.control.SetDNSConfig(d)
		s.control.UpdateNode(n)
		return nil, nil
	case "remove":
		s.mu.Lock()
		s.removed = true
		s.mu.Unlock()
		s.cut()
		return nil, nil
	case "own-relays":
		m := ownMap("relay.example.net")
		m.OmitDefaultRegions = true
		s.control.DERPMap = m
		return nil, nil
	case "down":
		s.mu.Lock()
		s.down = c.On
		s.mu.Unlock()
		if c.On {
			s.cut()
		}
		return nil, nil
	case "asked":
		s.mu.Lock()
		defer s.mu.Unlock()
		return slices.Sorted(slices.Values(s.asked)), nil
	case "published":
		s.mu.Lock()
		defer s.mu.Unlock()
		return slices.Clone(s.published), nil
	case "machines":
		var names []string
		for _, n := range s.control.AllNodes() {
			names = append(names, n.Hostinfo.Hostname())
		}
		return names, nil
	case "phone":
		s.hideCandidate()
		return s.reach(c.Address, c.Bytes, max(c.AtOnce, 1))
	case "phone-port":
		return s.takes(c.Address)
	}
	return nil, errors.New("no such command")
}

// hideCandidate takes from the phone's sight the entry that the control server
// makes for a machine that has begun to sign in again. Tailscale's own shows
// others nothing of it until then, and this one gives it the machine's
// address, which the phone would then dial.
func (s *standin) hideCandidate() {
	for _, n := range s.control.AllNodes() {
		if n.Hostinfo.Hostname() == machine && s.current != (key.NodePublic{}) && n.Key != s.current {
			n.ID, n.StableID, n.Addresses, n.AllowedIPs = 900, "candidate", nil, nil
			s.control.UpdateNode(n)
		}
	}
}

func (s *standin) cut() {
	s.mu.Lock()
	defer s.mu.Unlock()
	for c := range s.open {
		c.Close()
	}
}

// inNetwork is the phone, signed in the first time it's asked for.
func (s *standin) inNetwork(ctx context.Context) (*tsnet.Server, error) {
	if s.phone != nil {
		return s.phone, nil
	}
	netmon.RegisterInterfaceGetter(func() ([]netmon.Interface, error) {
		return []netmon.Interface{{
			Interface: &net.Interface{Index: 1, MTU: 1500, Name: "phone", Flags: net.FlagUp | net.FlagRunning},
			AltAddrs:  []net.Addr{&net.IPNet{IP: net.IPv4(192, 0, 2, 2).To4(), Mask: net.CIDRMask(24, 32)}},
		}}, nil
	})
	silent := func(string, ...any) {}
	p := &tsnet.Server{Hostname: "phone", Dir: filepath.Join(s.folder, "phone"), Store: new(mem.Store), Ephemeral: true,
		UserLogf: silent, Logf: silent}
	if err := p.Start(); err != nil {
		return nil, err
	}
	client, err := p.LocalClient()
	if err != nil {
		return nil, err
	}
	for {
		st, err := client.StatusWithoutPeers(ctx)
		if err != nil {
			return nil, err
		}
		if st.BackendState == "Running" {
			break
		}
		if st.AuthURL != "" {
			s.control.CompleteAuth(st.AuthURL)
		}
		time.Sleep(100 * time.Millisecond)
	}
	s.phone = p
	return p, nil
}

// reach opens the machine's secure port from the phone, as many times at once
// as it's told, and sends bytes on each. It answers how many came back the
// same, on all of them together.
func (s *standin) reach(address string, count, atOnce int) (any, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
	defer cancel()
	p, err := s.inNetwork(ctx)
	if err != nil {
		return nil, err
	}
	var all sync.WaitGroup
	came, failed := make([]int, atOnce), make([]error, atOnce)
	for i := range atOnce {
		all.Go(func() { came[i], failed[i] = echoed(ctx, p, address, count) })
	}
	all.Wait()
	sum := 0
	for _, n := range came {
		sum += n
	}
	return sum, errors.Join(failed...)
}

func echoed(ctx context.Context, p *tsnet.Server, address string, count int) (int, error) {
	c, err := p.Dial(ctx, "tcp", net.JoinHostPort(address, "443"))
	if err != nil {
		return 0, err
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(40 * time.Second))
	sent := make([]byte, count)
	rand.Read(sent)
	go func() {
		c.Write(sent)
		if half, ok := c.(interface{ CloseWrite() error }); ok {
			half.CloseWrite()
		}
	}()
	back, err := io.ReadAll(c)
	if err != nil {
		return 0, err
	}
	same := 0
	for same < len(back) && same < len(sent) && back[same] == sent[same] {
		same++
	}
	return same, nil
}

// takes says whether another port of the machine takes a connection.
func (s *standin) takes(address string) (any, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
	defer cancel()
	p, err := s.inNetwork(ctx)
	if err != nil {
		return nil, err
	}
	if _, err := netip.ParseAddrPort(address); err != nil {
		return nil, err
	}
	trying, stop := context.WithTimeout(ctx, 4*time.Second)
	defer stop()
	c, err := p.Dial(trying, "tcp", address)
	if err != nil {
		return false, nil
	}
	c.Close()
	return true, nil
}
