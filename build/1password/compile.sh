#!/bin/sh
# Builds one processor's library from the C: sh compile.sh aarch64|x86_64 SOURCES OUT
#
# It runs on Debian 13 for 64-bit Arm, with these packages at the versions in
# README.md: clang-19, lld-19, and for x86_64 libc6-dev-amd64-cross and
# libgcc-14-dev-amd64-cross. OUT is a new folder. The same sources and packages
# give the same bytes.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
machine=$1 sources=$(cd "$2" && pwd) out=$3
mkdir "$out" && out=$(cd "$out" && pwd)
cp "$here/shim.c" "$sources/shim.c"
cd "$sources"
case $machine in
aarch64)
    pinned=5a1fa828c7b507f22ff0e9c7d093079c260b43b717661a27106c7e3852568b46
    target= link= ;;
x86_64)
    pinned=6d89e5aac0887f927610c1ebfd98e3eb854c80f5b7c8cd7510979ce78a9157b1
    target="-isystem /usr/x86_64-linux-gnu/include"
    gcc=/usr/lib/gcc-cross/x86_64-linux-gnu/14
    link="--sysroot=/ -B/usr/x86_64-linux-gnu/lib -B$gcc -L/usr/x86_64-linux-gnu/lib -L$gcc -nostdlib" ;;
*) echo "aarch64 or x86_64" >&2; exit 1 ;;
esac
flags="--target=$machine-linux-gnu $target -fPIC -fvisibility=hidden -fno-math-errno -ffunction-sections -w -Irt -Ic
 -DWASM_RT_USE_MMAP=0 -DWASM_RT_MEMCHECK_BOUNDS_CHECK=1 -DWASM_RT_MEMCHECK_GUARD_PAGES=0"
ls c/core_*.c | xargs -P "$(nproc)" -I{} sh -c 'clang-19 '"$(echo $flags)"' -Oz -c "$1" -o "$2/$(basename "$1" .c).o"' _ {} "$out"
for name in c/hot.c shim.c rt/wasm-rt-impl.c rt/wasm-rt-mem-impl.c rt/wasm-rt-exceptions-impl.c; do
    clang-19 $flags -O2 -c "$name" -o "$out/$(basename "$name" .c).o"
done
cd "$out"
# The objects in a fixed order: another order gives other bytes.
clang-19 --target=$machine-linux-gnu $link -fuse-ld=lld -shared \
    -Wl,--build-id=none,--gc-sections,-s,-z,relro,-z,now,-z,noexecstack \
    -o "libonepassword-$machine.so" $(ls ./*.o | LC_ALL=C sort) -lm -lc
sha256sum -c - <<EOF
$pinned  libonepassword-$machine.so
EOF
