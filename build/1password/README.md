# Build 1Password's library

This page shows you how to build the two libraries that the [`1password`](../../1password/README.md) package carries, and check them against the ones in its folder. Nothing in this folder is part of the package.

1Password publishes the library beneath its SDKs as one WebAssembly file. Its SDKs run that file in an engine that compiles it as it runs, which an extension's fence doesn't allow. So the project translates the file to C, and compiles it ahead of time.

## What goes in

| Input | Release | Held to |
|---|---|---|
| `internal/wasm/core.wasm` of [1Password's Go SDK](https://github.com/1Password/onepassword-sdk-go) | `v0.5.0` | Its SHA-256, in `translate.sh` |
| `wasm2c` and its runtime, from [WABT](https://github.com/WebAssembly/wabt) | `1.0.42` | The SHA-256 of every C file they give, in `translate.sh` |
| `shim.c`, the library's host, and `split.py` | This folder | This repository's commit |
| Debian 13's `clang-19` and `lld-19` | `1:19.1.7-3+b1` | The SHA-256 of each library they make, in `compile.sh` |
| Debian 13's `libc6-dev` | `2.41-12+deb13u6` | The same |
| Debian 13's `libc6-dev-amd64-cross` and `libgcc-14-dev-amd64-cross` | `2.41-11cross1` and `14.2.0-19cross1` | The same |

## Before you begin

You need:

- The two releases in the table, each unpacked in a folder of its own.
- Python 3.
- A 64-bit Arm machine with Debian 13 and the packages in the table.

## Build the libraries

To build both libraries, follow these steps from this folder:

1. Translate the file to C. This takes a few seconds, on any machine that WABT has a release for:

   ```sh
   sh translate.sh SDK/internal/wasm/core.wasm WABT OUT
   ```

   Replace the following:

   - `SDK`: the folder of 1Password's Go SDK
   - `WABT`: the folder of WABT
   - `OUT`: a new folder for the C

2. On the Debian machine, compile it for each processor. Both together took about a minute on a virtual machine with four processors:

   ```sh
   sh compile.sh aarch64 OUT arm
   sh compile.sh x86_64 OUT x86
   ```

   Each run ends with the library's name and `OK`. The library is then the same, byte for byte, as the one in the package.

If a step says that a file isn't the pinned one, or that a checksum didn't match, then an input differs from the table.

## Move to a new release

A new release of 1Password's file changes every number here:

1. Find the functions that do the cryptography again, by where a sign-in's time goes. `translate.sh` lists them by number, and the numbers belong to one file.
2. Compare what the new file imports and exports with `shim.c`.
3. Build twice in two folders, compare, and move the pins.
4. Run the package's tests and its conformance run.
