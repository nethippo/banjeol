#!/usr/bin/env bash
# Build a native analyzer archive from a clean checkout on Ubuntu 24.04.
set -euo pipefail
cd "$(dirname "$0")/.."
case "$(uname -sm)" in
  "Linux x86_64") arch=amd64 ;;
  "Linux aarch64") arch=arm64 ;;
  *) echo 'Use Linux x86_64 or aarch64' >&2; exit 1 ;;
esac
name="banjeol-koa2-linux-$arch"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
dest="$work/$name"
mkdir -p "$dest"/{build,include,data,tools,tests}
make -B build/libbanjeol.so.1
install -m 0755 build/libbanjeol.so.1 "$dest/build/"
strip --strip-unneeded "$dest/build/libbanjeol.so.1"
install -m 0644 include/ko_api.h "$dest/include/"
install -m 0644 data/{COPYING,ko-bundled.koa2,ko-lite.koa2} "$dest/data/"
install -m 0644 tools/redis_install.py "$dest/tools/"
install -m 0644 tests/{contract.py,raw-inputs.tsv,domain-inputs.tsv} "$dest/tests/"
install -m 0644 packaging/README.md "$dest/README.md"
python3 - "$arch" "$dest" <<'PY'
import json
from pathlib import Path
import sys
profile = json.loads(Path('profile.json').read_text(encoding='utf-8'))
profile['arch'] = 'linux/' + sys.argv[1]
del profile['profiles']['local']
(Path(sys.argv[2]) / 'profile.json').write_text(json.dumps(profile, indent=2) + '\n', encoding='utf-8')
PY
(
  cd "$dest"
  python3 -B tools/redis_install.py --check
  python3 -B tools/redis_install.py --profile lite --check
  sha256sum README.md profile.json build/* data/* include/* tests/* tools/* > SHA256SUMS
)
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$work" -cf - "$name" |
  gzip -n > "build/$name.tar.gz"
sha256sum "build/$name.tar.gz"
