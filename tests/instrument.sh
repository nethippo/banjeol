#!/usr/bin/env bash
# Run after the normal Linux CMake module build. Reuse its exact linker inputs.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
rs=$(realpath "$1")
art=$(realpath "$2")
build="$rs/bin/linux-$(uname -m)-release/search-community"
cd "$build"
cc -fPIC -c -I"$rs/deps/snowball/include" "$root/tests/wrap.c" -o "$art/wrap.o"
python3 - "$art" <<'PY'
import shlex,subprocess,sys
from pathlib import Path
args=shlex.split(Path('CMakeFiles/redisearch.dir/link.txt').read_text())
i=args.index('-o')+1
assert args[i]=='redisearch.so'
args[i:i+1]=[sys.argv[1]+'/counted.so',sys.argv[1]+'/wrap.o','-Wl,--wrap=sb_stemmer_new,--wrap=sb_stemmer_stem']
subprocess.run(args,check=True)
PY
cd "$root"
for lang in english ko; do
    KO_ARTIFACTS="$art" PYTHONPATH=tests "${PYTHON:-python3}" -B - "$lang" 2>"$art/$lang.calls" <<'PY'
import sys
from server import *
lang=sys.argv[1]
with server('counted') as c:
    c.execute_command('FT.CREATE','idx','LANGUAGE',lang,'SCHEMA','body','TEXT')
    text,q=('학생이 한국어를 공부했다','공부') if lang=='ko' else ('working','work')
    c.hset('doc:1','body',text)
    assert docs(c,'idx',q)==['doc:1']
    assert count(c,'idx',q)==1
PY
    echo "$lang new=$(grep -c '^CALL_NEW ' "$art/$lang.calls" || :) stem=$(grep -c '^CALL_STEM' "$art/$lang.calls" || :)"
done
grep -q '^CALL_NEW english' "$art/english.calls"
grep -q '^CALL_STEM' "$art/english.calls"
if grep -q '^CALL_' "$art/ko.calls"; then exit 1; fi
