#!/usr/bin/env bash
# Apply the host changes and install the three source files in a clean checkout.
set -euo pipefail
if [[ $# -ne 1 ]]; then
    echo "Usage: $0 /path/to/RediSearch" >&2
    exit 2
fi
base=024cf2f5133f93ce50c035915d0467b724dffdad
root=$(cd "$(dirname "$0")/.." && pwd)
rs=$(git -C "$1" rev-parse --show-toplevel)
cd "$rs"
if [[ $(git rev-parse HEAD) != "$base" ]]; then
    echo "Expected RediSearch $base" >&2
    exit 1
fi
patch="$root/integration/redisearch-024cf2f51.patch"
sources=("$root"/integration/redisearch/ko-banjeol.{c,h} "$root"/include/ko_api.h)
for file in "${sources[@]}"; do
    target="src/${file##*/}"
    if [[ ! -f "$file" || -e "$target" || -L "$target" ]]; then
        echo "Missing source or occupied path $target" >&2
        exit 1
    fi
done
git apply --check --whitespace=error-all "$patch"
git apply --whitespace=error-all "$patch"
cp "${sources[@]}" src/
echo "Banjeol integration applied to $rs"
