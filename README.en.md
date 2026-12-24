# Banjeol (반절)

[한국어](README.md) · **English** · [Redis Search results](reports/redis-search/README.md) · [Download the report (PDF)](reports/redis-search/banjeol-redis-search-en.pdf) · [Vector search study (PDF)](reports/korean-retrieval/banjeol-retrieval-en.pdf)

**Banjeol is a Korean text analyzer for Redis Search.** Search for `공부` (study) and find both `공부를` (study with an object particle) and `공부했다` (studied). The result excludes `공부방` (study room). The original text stays in the Redis hash, and the same filter works in `FT.SEARCH` and `FT.AGGREGATE`.

[Linux binaries](#linux-binary-downloads) · [Download KOA2](#download-koa2) · [Linux installation](#linux-installation) · [Docker installation](#docker-installation) · [Try the analyzer](#try-the-analyzer) · [Search in Redis](#search-in-redis) · [Build the server](#build-the-server) · [Scope](#scope) · [Results](#results)

> **Prerequisite for Redis** · This project supplies `LANGUAGE ko` and `search-ko-*` through a [patch to RediSearch](integration/redisearch-024cf2f51.patch). Use the patched module for the Redis examples. You can run the standalone analyzer without Redis.

> **Dictionary change** · `bundled` now contains 12,000 headwords. Use `lite` to restore v2 snapshots from the previous 1,496-headword default. Reindex source HASH records on a fresh instance when changing mappings. See [verification and migration (Korean)](reports/dictionary-profiles/README.md).

## Why Banjeol?

A customer looking for `결제` (payment) may want both “결제를 취소했어요” (I cancelled the payment) and “카드로 결제했습니다” (I paid by card). Splitting text on whitespace leaves particles and verb endings attached to words. A prefix query can recover those forms, but it can also match unrelated compounds.

Banjeol uses the same dictionary when indexing and searching. Looking up `공부했다` gives the dictionary form `공부하다` (to study). A separate, bidirectional rule connects that verb to the noun `공부`. Banjeol limits this rule to [19 reviewed noun and verb pairs](data/pairs.txt).

| Text in the document | How Banjeol interprets it | Match for `공부` |
|---|---|---|
| 공부 | The noun itself | Yes |
| 공부를 | A listed form of the noun with the object particle 를 | Yes |
| 공부했다 | A past-tense form of 공부하다, paired with 공부 | Yes |
| 공부방 | A distinct word meaning “study room” | No |

The [RediSearch integration](integration/redisearch/ko-banjeol.c) calls the analyzer directly so search and aggregation share the same rules without rewriting the document. The index keeps the original token and its lemma at the same position so highlights show the words the author wrote. With lazy loading, a server that only uses other languages can leave the Korean library and dictionary unloaded.

## Linux binary downloads

**Tokenizer v2 requires the matching Search module and a fresh Korean index.** The [earlier GitHub packages](https://github.com/nethippo/banjeol/releases/tag/koa2-linux-1) contain tokenizer v1. Keep them with their original module for rollback. See the [migration procedure](reports/tokenizer-v2/README.en.md) before upgrading.

Build the archive for your Linux CPU with the commands below on Ubuntu 24.04. The installer verifies the bundled KOA2 image. Run it against the v2 module from [Build the server](#build-the-server).

~~~sh
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) exit 1 ;;
esac
bash tools/package_linux.sh
pkg="banjeol-koa2-linux-$arch"
tar -xzf "build/$pkg.tar.gz"
cd "$pkg"
sha256sum -c SHA256SUMS
python3 -B tools/redis_install.py --check
python3 -B tools/redis_install.py --module /path/to/direct.so --prefix "$PWD/redis-koa2-v2"
~~~

## Download KOA2

You need Git, Make, a C11 compiler and Python 3. Cloning the default branch, `main`, downloads the [bundled KOA2 dictionary](data/ko-bundled.koa2) and the [lite dictionary](data/ko-lite.koa2) with the source. If you have a source archive, extract it and start with `make redis-check` in its root directory.

```sh
git clone https://github.com/nethippo/banjeol.git
cd banjeol
make redis-check
```

Check that `profile.json` in your source tree has `tokenizer_version` set to 2. Apply the v2 changes first if you have a v1 checkout. The installer rejects unversioned modules.

`make redis-check` builds the library, checks the format, size and [SHA-256](profile.json), and runs the [analyzer tests](tests/contract.py). Expect **KOA2 shared · 12,000 headwords · 128,675 lookup keys · 524,958 bytes** for the default `bundled` profile. Installation and lazy loading use the local file and need no further dictionary download.

Check the lightweight dictionary with `make redis-check REDIS_PROFILE=lite`. For the Linux archive, add `--profile lite` to the installation command. The `lite` image contains 1,496 headwords and 8,183 lookup keys in 69,765 bytes.

- For a first installation, [build the server](#build-the-server) to obtain the patched module.
- Use the v2 library and module together. See [Linux installation](#linux-installation) and [Docker installation](#docker-installation).
- When upgrading, verify that `format` in `profile.json` is `KOA2` and update the library too. Older KOA1-only libraries cannot read KOA2 files.

## Try the analyzer

These commands exercise both dictionaries without Redis. They compare the installed mappings and finish with the 12,000-headword default. A successful `cmp` prints nothing.

```sh
make check-profiles
make PROFILE=lite check
cmp data/ko-lite.koa2 build/ko.bin
make PROFILE=bundled FORMAT=shared check
cmp data/ko-bundled.koa2 build/ko.bin
```

<details>
<summary>Analyze a sentence in C on Linux or macOS</summary>

Run this from the repository root. It prints `학생` (student), `한국어` (Korean) and `공부하다` (to study), one per line.

```sh
cat > build/try-ko.c <<'C'
#include "ko_api.h"
#include <stdio.h>
#include <string.h>

int main(void) {
    const KoApi *api = ko_get_api_v1();
    KoDictionary *dict = api->open("build/ko.bin");
    if (!dict) return 1;
    const char *s = "학생이 한국어를 공부했다";
    size_t pos = 0;
    KoTerm t;
    int status;
    while ((status = api->next(dict, s, strlen(s), &pos, 0, &t)) == KO_TERM) {
        const char *word = t.lemma ? t.lemma : t.surface;
        size_t len = t.lemma ? t.lemma_len : t.length;
        printf("%.*s\n", (int)len, word);
    }
    api->close(dict);
    return status == KO_END ? 0 : 1;
}
C
cc -std=c11 -Iinclude build/try-ko.c src/ko.c -o build/try-ko
./build/try-ko
```

The [C API](include/ko_api.h) returns one token and its original byte range per call to `next`. When a word has no listed lemma, use `surface`. The library owns the `lemma` and `pair` pointers until you close the dictionary.

</details>

Only generation and testing use Python. The C11 analyzer runs independently of Redis, Python and Snowball.

## Search in Redis

Already running the patched server? Open `redis-cli` on an empty test instance and start at [index four documents](#index-four-documents). For a new installation, [follow the Docker installation](#docker-installation) to create the local image `banjeol:demo`, then run the commands below. They expose no host ports.

```sh
docker run --name banjeol-demo --rm -d --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=64m banjeol:demo
docker exec -it banjeol-demo redis-cli -2 --raw
```

### Index four documents

This example starts with an empty prefix. For existing documents, omit `SKIPINITIALSCAN` and wait for `indexing` to reach zero in `FT.INFO`.

```redis
INFO search_ko
FT.CREATE bj:demo ON HASH PREFIX 1 bj:doc: LANGUAGE ko STOPWORDS 0 SKIPINITIALSCAN SCHEMA body TEXT category TAG
HSET bj:doc:1 body "학생이 한국어를 공부했다" category 학습
HSET bj:doc:2 body "한국어 공부를 시작했다" category 학습
HSET bj:doc:3 body "공부방" category 장소
HSET bj:doc:4 body "공부" category 메모
```

### Compare the matches

```redis
FT.SEARCH bj:demo "@body:공부" LANGUAGE ko NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부하다" NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부했다" NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부" VERBATIM NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부*" NOCONTENT DIALECT 2
```

| Query | Expected document IDs (suffixes) | Interpretation |
|---|---|---|
| `공부`, `공부하다` or `공부했다` | 1, 2, 4 | Same matches for the noun, dictionary form and past tense. Their order may differ. |
| `공부` with `VERBATIM` | 4 | Disables query expansion. Only the standalone token matches here. |
| `공부*` | 1, 2, 3, 4 | The prefix also matches the compound `공부방`. |

### Count by category and highlight the original text

```redis
FT.AGGREGATE bj:demo "@body:공부하다" LANGUAGE korean GROUPBY 1 @category REDUCE COUNT 0 AS n SORTBY 2 @n DESC DIALECT 2
FT.SEARCH bj:demo "@body:공부" HIGHLIGHT FIELDS 1 body RETURN 1 body DIALECT 2
```

The aggregate returns `학습` (learning) with **2** documents and `메모` (note) with **1**. Document 1 shows `학생이 한국어를 <b>공부했다</b>`. The patched build accepts both `ko` and `korean`. If you omit the language, the query inherits the index default.

```redis
CONFIG GET search-ko-*
INFO search_ko
FT.INFO bj:demo
```

On a fresh server configured for lazy loading, `search_ko_loaded` and `search_ko_load_count` move from 0 to 1 on the first Korean index. Check that `search_ko_load_failures` is 0 and that `FT.INFO` reports four documents and no indexing errors. Exit the CLI and run `docker stop banjeol-demo` to remove the temporary container and its data.

## Build the server

These commands select build paths for Ubuntu 24.04 on ARM64 and x86-64. Redis integration was tested on ARM64. The x86-64 analyzer was tested separately under emulation. Run them from the Banjeol repository root in the same shell.

1. Build `redis-server` and `redis-cli` from [Redis development build 8.9.241](https://github.com/redis/redis/commit/dce0c76d). Set `REDIS_SRC` to the absolute path of the Redis source directory.
2. Install Rust, CMake and the other prerequisites in the [pinned RediSearch build guide](https://github.com/RediSearch/RediSearch/blob/024cf2f5133f93ce50c035915d0467b724dffdad/developer.md). The integration tests used redis-py 8.2.1.
3. Save the original module for comparison and restore tests. Run the [patch script](integration/apply.sh) once on the fresh checkout. It installs the analyzer bridge and the matching Rust FFI header, so leave header regeneration off.

```sh
: "${REDIS_SRC:?Set REDIS_SRC to the Redis source directory}"
export PATH="$REDIS_SRC/src:$PATH"
export REDISEARCH_SRC="$PWD/../RediSearch-banjeol"
case "$(uname -m)" in
  x86_64) arch=amd64; rs_arch=x64 ;;
  aarch64) arch=arm64; rs_arch=aarch64 ;;
  *) echo "Supported Linux CPUs: x86_64, aarch64" >&2; exit 1 ;;
esac
export KO_ARTIFACTS="$PWD/build/linux-$arch"
mkdir -p "$KO_ARTIFACTS/bin"
git clone https://github.com/RediSearch/RediSearch.git "$REDISEARCH_SRC"
git -C "$REDISEARCH_SRC" checkout --detach 024cf2f5133f93ce50c035915d0467b724dffdad
git -C "$REDISEARCH_SRC" submodule update --init --recursive
export RS_MODULE="$REDISEARCH_SRC/bin/linux-$rs_arch-release/search-community/redisearch.so"
(cd "$REDISEARCH_SRC" && ./build.sh TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
cp "$RS_MODULE" "$KO_ARTIFACTS/baseline.so"
./integration/apply.sh "$REDISEARCH_SRC"
(cd "$REDISEARCH_SRC" && ./build.sh TESTS FORCE ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
cp "$RS_MODULE" "$KO_ARTIFACTS/direct.so"
(cd "$REDISEARCH_SRC" && ./build.sh RUN_UNIT_TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
```

`baseline.so` is the original module. `direct.so` includes Korean support. The integration tests use temporary Unix sockets.

```sh
cp "$REDIS_SRC/src/redis-server" "$REDIS_SRC/src/redis-cli" "$KO_ARTIFACTS/bin/"
make PROFILE=bundled FORMAT=shared check
python3 -B tests/redis_install.py
python3 -B tests/redis_profiles.py
python3 -B tests/loading.py
python3 -B tests/integration.py
python3 -B tests/examples.py
python3 -B tests/restore.py
python3 -B tests/tokenizer_v2.py
python3 -B tests/dictionary_encoding.py
python3 -B tests/load_cost.py
```

## Linux installation

After [downloading KOA2](#download-koa2), run these commands from the Banjeol root. Set `KO_ARTIFACTS` to the directory containing the patched `direct.so` and the test binaries `bin/redis-server` and `bin/redis-cli`. If you followed [build the server](#build-the-server), keep using the same shell.

```sh
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) echo "Supported Linux CPUs: x86_64, aarch64" >&2; exit 1 ;;
esac
export KO_ARTIFACTS="${KO_ARTIFACTS:-$PWD/build/linux-$arch}"
make redis-install
cat build/redis-koa2/banjeol.conf
```

The [installer](tools/redis_install.py) creates a fresh `build/redis-koa2/` containing `lib/redisearch.so`, `lib/libbanjeol.so.1`, `lib/ko.bin`, `COPYING` and `banjeol.conf`. The default `bundled` profile is independent of any prior `build/ko.bin` or local dictionary sources.

To install the previous 1,496-headword mapping into a separate directory, use `make redis-install REDIS_PROFILE=lite REDIS_PREFIX="$PWD/build/redis-koa2-lite"`.

**To configure an existing Redis server**, choose a new location readable by its service account. For example, run `make redis-install REDIS_PREFIX=/opt/banjeol/koa2-v2` with permission to write there. Put the printed line `include "/opt/banjeol/koa2-v2/banjeol.conf"` in the target `redis.conf`. Replace any existing Search module load directive so Redis loads Search only once. Review the absolute paths and [unstable feature setting](#loading-options) before scheduling a restart. The installer leaves the running service and its configuration untouched.

> **Existing indexes** · v2 rejects v1 Korean snapshots even with identical dictionaries. Keep the original installation intact and rebuild from the HASH records on a separate v2 instance. [Migration and rollback](reports/tokenizer-v2/README.en.md).

**To try an isolated server**, use the default install path and run the commands below. The test instance only listens on a private Unix socket and has persistence disabled.

```sh
run=$(mktemp -d)
"$KO_ARTIFACTS/bin/redis-server" "$PWD/build/redis-koa2/banjeol.conf" \
  --port 0 --unixsocket "$run/redis.sock" --dir "$run" --save "" --appendonly no \
  --daemonize yes --logfile "$run/redis.log"
for i in $(seq 1 100); do
  [ -S "$run/redis.sock" ] && break
  sleep 0.05
done
"$KO_ARTIFACTS/bin/redis-cli" -s "$run/redis.sock" -2 --raw
```

Continue at [index four documents](#index-four-documents). After creating the first index, check `INFO search_ko` for `search_ko_dictionary_entries:128675`, `search_ko_dictionary_bytes:524958` and `search_ko_load_failures:0`. Run `SHUTDOWN NOSAVE` **only in the CLI connected to this temporary socket** when finished. For startup issues, inspect `$run/redis.log` for incorrect paths, file permissions or a duplicate module. On a running server, check paths via `CONFIG GET search-ko-*`.

For `lite`, expect `search_ko_dictionary_entries:8183` and `search_ko_dictionary_bytes:69765`.

## Docker installation

Use the artifacts from [Build the server](#build-the-server). Docker uses a pinned Ubuntu base and installs runtime libraries from Ubuntu repositories. The build needs network access. Run the smoke tests in an isolated container.

```sh
make redis-check
context=$(mktemp -d)
bash docker/package.sh "$KO_ARTIFACTS" "$context"
docker build -t banjeol:demo "$context"
bash docker/smoke.sh banjeol:demo
bash docker/scores.sh banjeol:demo
```

## Loading options

The [sample configuration](docker/redis.conf) uses these paths inside the container. Use absolute paths to trusted files for your own installation.

```conf
search-enable-unstable-features yes
search-ko-load-mode lazy
search-ko-library /opt/redis/lib/libbanjeol.so.1
search-ko-dictionary /opt/redis/lib/ko.bin
loadmodule /opt/redis/lib/redisearch.so
```

| Mode | When the analyzer loads and how errors behave |
|---|---|
| `lazy` (default) | Synchronously on the first Korean index creation or restore of a Korean RDB. If creation fails, fix the files and retry. |
| `eager` | At module startup. A loading failure stops initialization. |
| `disabled` | Leaves the analyzer unloaded and rejects Korean index creation. |

The process reuses the library and dictionary after loading. The three startup-only options are visible via `CONFIG GET`. Unset paths fall back to `RS_KO_LIBRARY` and `RS_KO_DICTIONARY`. With both paths empty, `lazy` becomes `disabled`. In an active mode, a missing path or a relative path prevents startup. Enabling unstable features also affects other experimental functionality.

## Dictionary formats

| Profile | Headwords / keys | KOA1 | KOA2 shared |
|---|---:|---:|---:|
| `bundled` | 12,000 / 128,675 | 3,317,205 B | 524,958 B |
| `lite` | 1,496 / 8,183 | 190,764 B | 69,765 B |
| `local` | 12,000 / 128,672 | 3,317,139 B | 524,980 B |

- Both [shipped profiles](data/README.md) work offline. Select `PROFILE=lite` for standalone builds, `REDIS_PROFILE=lite` for Redis installs and `REDIS_PROFILE=lite bash docker/package.sh "$KO_ARTIFACTS" "$context"` for a fresh Docker context. Both settings default to `bundled` independently.
- The former `local` mapping requires the original `data/lexicon.tsv` and `data/guards.txt` in a source checkout. Use `make redis-install REDIS_PROFILE=local REDIS_PREFIX="$PWD/build/redis-koa2-local"` for that exact mapping. Changing to the new 12,000-headword default still requires reindexing.
- The build produces `build/ko.bin` and either `build/libbanjeol.so.1` (Linux) or `build/libbanjeol.1.dylib` (macOS). Check the file sizes and SHA-256 values in [profile.json](profile.json) for your checkout. RDB restore rejects a different dictionary mapping fingerprint. When mappings change, use a fresh process and reindex the original text into a new index.
- The KOA2 library also reads KOA1. Run `make PROFILE=bundled compare` to compare five layouts or use the `layouts` target to generate them. The `legacy` target writes a separate `build/ko-bundled-koa1.bin`. To generate a KOA1 `ko.bin`, use `make PROFILE=bundled FORMAT=koa1 check`. The standalone generator defaults to KOA1.
- Additional checks include `make PROFILE=bundled sanitize`, `make PROFILE=bundled callbench` and, with GNU ld on Linux, `make PROFILE=bundled memory`.

## Scope

- Tested on a single node with in-memory HASH documents and TEXT fields. `NOSTEM` skips lemma expansion for a field. Quoted phrases, TAG fields and prefix queries follow their own matching rules.
- Banjeol handles unknown and ambiguous forms conservatively. It does not resolve every Korean inflection or support arbitrary substring matching.
- JSON, per-document language overrides, `NOFIELDS`, `PHONETIC` and custom `EXPANDER` options are outside the supported scope. AOF, replication, clustering and restoring Korean RDBs on stock builds remain unverified. See the [test notes and known issues (Korean)](REPORT.md).

## Results

| Question | Reading |
|---|---|
| How do the two dictionaries compare? | [12,000 vs 1,496 headwords (Korean)](reports/dictionary-profiles/README.md) |
| How do prefix, synonym and Korean queries compare? | [Redis Search results](reports/redis-search/README.md) · [English PDF](reports/redis-search/banjeol-redis-search-en.pdf) |
| How much smaller is the dictionary and what happened to request latency? | [KOA2 benchmarks (Korean)](https://github.com/nethippo/banjeol/blob/930bd1d02c362af20997ab05c70be86dcbbfd88e/reports/koa2/README.md) |
| Do lemmas in embedding inputs affect rankings? | [English paper (PDF)](reports/korean-retrieval/banjeol-retrieval-en.pdf) · [LaTeX](reports/korean-retrieval/banjeol-retrieval-en.tex) · [Relevance labels](reports/korean-retrieval/relevance.csv) |

`LANGUAGE ko` controls analysis of TEXT fields. Stored vectors stay unchanged. In the vector study, the application prepared expanded text before sending it to the embedding model.
