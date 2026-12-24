#!/usr/bin/env bash
# Local experiment only. On Ubuntu 24.04 use the container distribution for runtime libraries.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
art=$(realpath "$1")
out=$2
python3 -B "$root/tools/redis_install.py" --docker --profile "${REDIS_PROFILE:-bundled}" \
  --module "$art/direct.so" --prefix "$out"
mkdir -p "$out/bin"
install -m 0755 "$art"/bin/redis-{server,cli} "$out/bin/"
install -m 0444 "$root"/docker/{Dockerfile,redis.conf} "$out/"
cd "$out"
strip --strip-unneeded bin/redis-server bin/redis-cli lib/{redisearch.so,libbanjeol.so.1}
chmod 0555 bin/* lib/*.so*
sha256sum bin/* lib/* redis.conf COPYING > SHA256SUMS
