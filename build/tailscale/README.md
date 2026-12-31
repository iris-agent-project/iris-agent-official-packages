# Build Tailscale's library

This page shows you how to build the two libraries that the [`tailscale`](../../tailscale/README.md) package carries, check them against the ones in its folder, and run the tests that need a network. Nothing in this folder is part of the package.

Tailscale's client is written in Go, and offers a program a way to join a network by itself, `tsnet`. `library.go` makes that a C library, which the package's Python program loads.

## What goes in

| Input | Release | Held to |
|---|---|---|
| [Tailscale's client](https://github.com/tailscale/tailscale), and each Go module it uses | `v1.106.8`, and those in `go.mod` | The checksums in `go.sum` |
| [Go](https://go.dev/dl/) | `1.27.5` | The version in `go.mod`, and the SHA-256 of each library it makes, in `build.sh` |
| `library.go`, and `tags`, which says what is left out | This folder | This repository's commit |
| Debian 13's `gcc-14` and `libc6-dev` | `14.2.0-19` and `2.41-12+deb13u6` | The SHA-256 of each library they make |
| Debian 13's `gcc-14-x86-64-linux-gnu` and `libc6-dev-amd64-cross` | `14.2.0-19cross1` and `2.41-11cross1` | The same |

## What is left out

`tags` keeps what the package uses and leaves out all else that Tailscale lets a build leave out. `build.sh` stops if one of these is in the library:

- **The log service.** Tailscale's client sends its logs to Tailscale by default. This one can't: the code that sends them isn't in the library. The service's name is still there on x86, where Tailscale's code compares a host with it.
- **Direct connections.** The program's fence has no way out but the system's proxy, so every connection goes by a relay.
- **Tailscale's web server and its SSH server.** The library hands each connection to My Agent unread.

## Build the libraries

You need a 64-bit Arm machine with Debian 13, the packages in the table, and Go. To build both libraries, run these commands from this folder:

```sh
sh build.sh aarch64 arm
sh build.sh x86_64 x86
```

Each takes about a minute on a virtual machine with four processors, and ends with the library's name and `OK`. The library is then the same, byte for byte, as the one in the package.

If a checksum doesn't match, an input differs from the table.

## Run the tests with a network

`standin` is a Tailscale network that doesn't exist: Tailscale's own control server for tests, two relays, the proxy, and a phone. It needs no account and reaches nothing outside the machine. To test the package in it, follow these steps:

1. From this folder, build it. It keeps one part that the library leaves out, which the control server is made of:

   ```sh
   go build -tags "$(go run ./tags | sed 's/ts_omit_tailnetlock,//')" -o /tmp/standin ./standin
   ```

2. From the repository's top, on Linux with the SDK installed, run the tests:

   ```sh
   TAILSCALE_STANDIN=/tmp/standin python3.14 -m unittest tests.test_tailscale
   ```

Without `TAILSCALE_STANDIN`, the tests that need the network are skipped.

## Move to a new release

1. Read Tailscale's changes since the last release, for anything about signing in, relays, certificates or what a build leaves out.
2. Change the version in `go.mod`, and run `go mod tidy`.
3. Build twice in two folders, compare, and move the pins in `build.sh`.
4. Write the notices again: `sh notices.sh > ../../tailscale/program/lib/NOTICE.txt`.
5. Run the package's tests with the network, and its conformance run.
6. Try it with a real Tailscale network, which the stand-in isn't.
