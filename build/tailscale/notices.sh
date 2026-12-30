#!/bin/sh
# Writes the notices of all that the libraries are built from: sh notices.sh > NOTICE.txt
#
# It takes each Go module that either processor's library links, and copies the
# licence files at its top, and those in the folders of the packages it uses.
set -eu
cd "$(dirname "$0")"
export GOTOOLCHAIN=local GOFLAGS=-mod=readonly GOWORK=off GOENV=off LC_ALL=C
tags=$(go run ./tags)
used=$(for arch in arm64 amd64; do
    CGO_ENABLED=1 GOOS=linux GOARCH=$arch go list -deps -tags "$tags" \
        -f '{{with .Module}}{{if .Version}}{{.Path}} {{.Version}} {{.Dir}} {{$.Dir}}{{end}}{{end}}' .
done | sort -u)
cat <<EOF
The libraries in this folder are built from the following, by build/tailscale in
https://github.com/iris-agent-project/iris-agent-official-packages. The licence
of each follows its name.

Tailscale is a registered trademark of Tailscale Inc. The My Agent Project makes
this extension, and Tailscale neither makes nor endorses it.
EOF
show() {
    printf '\n%s\n%s\n\n' "================================================================================" "$1"
    shift
    for file in "$@"; do cat "$file"; echo; done
}
show "The Go standard library and runtime, $(go env GOVERSION)" "$(go env GOROOT)/LICENSE" "$(go env GOROOT)/PATENTS"
echo "$used" | cut -d' ' -f1-3 | sort -u | while read -r path version top; do
    files=$(echo "$used" | awk -v m="$path" '$1 == m { print $4 }' | while read -r folder; do
        while :; do
            for file in "$folder"/LICENSE* "$folder"/LICENCE* "$folder"/COPYING* "$folder"/NOTICE* "$folder"/PATENTS*; do
                [ -f "$file" ] && echo "$file"
            done
            [ "$folder" = "$top" ] && break
            folder=$(dirname "$folder")
        done
    done | sort -u)
    [ -n "$files" ] || { echo "$path has no licence file." >&2; exit 1; }
    # shellcheck disable=SC2086 # a file a word
    show "$path $version" $files
done
