#!/bin/sh
# Turns 1Password's library into C, on any machine: sh translate.sh CORE_WASM WABT OUT
#
# CORE_WASM is internal/wasm/core.wasm of github.com/1Password/onepassword-sdk-go
# at v0.5.0. WABT is the folder of WebAssembly/wabt's release 1.0.42. Each file
# used is held to the digest below, and so is the C, which is the same on every
# machine. OUT is a new folder.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
core=$1 wabt=$2 out=$3
digest() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
held() { [ "$(digest "$1" | cut -d' ' -f1)" = "$2" ] || { echo "not the pinned file: $1" >&2; exit 1; }; }

held "$core" 63e47f361fd31c35fd702db07d957e8b43ab3efd9fd0d84b9b6afbc2c16cfc87
mkdir "$out" "$out/whole" "$out/c" "$out/rt"
for name in wasm-rt-exceptions-impl.c wasm-rt-exceptions.h wasm-rt-impl-tableops.inc wasm-rt-impl.c wasm-rt-impl.h \
    wasm-rt-mem-impl-helper.inc wasm-rt-mem-impl.c wasm-rt.h; do
    cp "$(find "$wabt" -name "$name" | head -n 1)" "$out/rt/$name"
done
"$wabt/bin/wasm2c" "$core" --no-debug-names -n opcore --num-outputs=16 -o "$out/whole/core.c"
# The functions that do the cryptography, by their number in the file. They're
# built for speed and the rest for size: signing in spends its time in them.
python3 "$here/split.py" "$out/whole" "$out/c" \
    130,131,167,243,604,761,1064,1407,1408,1409,1508,1511,1552,1554,1556,1582
rm -r "$out/whole"
(cd "$out" && digest $(find c rt -type f | LC_ALL=C sort)) | sed 's/\*//' >"$out/digests"
held "$out/digests" e1a04e09b90872bf11f9b27b064ad6463691cf5339e5744295790a7fcb873805
