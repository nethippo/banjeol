#!/usr/bin/env bash
# Local experiment only. On Ubuntu 24.04 prepare an offline build context.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
art=$(realpath "$1")
out=$2
mkdir -p "$out/bin" "$out/lib"
install -m 0755 "$art"/bin/redis-{server,cli} "$out/bin/"
install -m 0755 "$art/direct.so" "$out/lib/redisearch.so"
install -m 0755 "$root/build/libbanjeol.so.1" "$out/lib/"
install -m 0444 "$root/build/ko.bin" "$out/lib/"
install -m 0444 "$root"/docker/{Dockerfile,redis.conf} "$root/data/COPYING" "$out/"
for soname in libssl.so.3 libcrypto.so.3 libstdc++.so.6 libgcc_s.so.1; do
  install -m 0755 "/lib/$(uname -m)-linux-gnu/$soname" "$out/lib/$soname"
done
cd "$out"
strip --strip-unneeded bin/redis-server bin/redis-cli lib/{redisearch.so,libbanjeol.so.1}
chmod 0555 bin/* lib/*.so*
sha256sum bin/* lib/* redis.conf COPYING > SHA256SUMS
