#!/bin/sh
# Builds one processor's library: sh build.sh aarch64|x86_64 OUT
#
# It runs on Debian 13 for 64-bit Arm, with the Go release and the packages at
# the versions in README.md. OUT is a new folder. The same sources and packages
# give the same bytes.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
machine=$1 out=$2
mkdir "$out" && out=$(cd "$out" && pwd)
case $machine in
aarch64)
    pinned=f1af7fee59b7d2206c7e24d44c1a88bb8731be100460aa07fb3c15c3aba6d9ad
    arch=arm64 compiler=aarch64-linux-gnu-gcc-14 ;;
x86_64)
    pinned=c5fab83cbe722d57a62172ce8b3a00947c4220cacc985188b9033b61d304cc13
    arch=amd64 compiler=x86_64-linux-gnu-gcc-14 ;;
*) echo "aarch64 or x86_64" >&2; exit 1 ;;
esac
cd "$here"
# The Go release that go.mod names, and no other. Nothing of this machine's own
# settings goes in.
export GOTOOLCHAIN=local GOFLAGS=-mod=readonly GOWORK=off GOENV=off GOEXPERIMENT=
wanted=go$(sed -n 's/^go //p' go.mod)
[ "$(go env GOVERSION)" = "$wanted" ] || { echo "This takes $wanted." >&2; exit 1; }
tags=$(go run ./tags)
for left_out in logtail udptransport serve ssh; do
    case ",$tags," in
    *",ts_omit_$left_out,"*) ;;
    *) echo "The build has $left_out in it." >&2; exit 1 ;;
    esac
done
name=libtailscale-$machine.so
CGO_ENABLED=1 GOOS=linux GOARCH=$arch CC=$compiler CGO_CFLAGS=-O2 CGO_LDFLAGS=-O2 \
    go build -trimpath -buildvcs=false -buildmode=c-shared -tags "$tags" \
    -ldflags "-s -w -buildid=" -o "$out/$name" .
rm "$out/${name%.so}.h"
# A stripped library still names its functions: none is the one that sends logs.
if grep -qF 'tailscale.com/logtail.(*Logger).upload' "$out/$name"; then
    echo "The library has the log service in it." >&2
    exit 1
fi
cd "$out"
sha256sum -c - <<EOF
$pinned  $name
EOF
