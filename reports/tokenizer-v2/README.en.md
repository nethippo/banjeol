# Banjeol tokenizer v2 verification and migration

[한국어](README.md)

> This historical test used the original 1,496-headword default. That dictionary is now `lite`. See the [current profile report (Korean)](../dictionary-profiles/README.md).

**Install the v2 Search module and analyzer together and rebuild Korean indexes.** Token boundaries changed. A v1 Korean index prevents the v2 server from restoring its RDB even if the dictionary is identical.

We applied the v2 changes to Banjeol `a34b6ee` and RediSearch `024cf2f5133f93ce50c035915d0467b724dffdad`. Integration ran on Linux ARM64 with Redis `8.9.241 (dce0c76d)` on disposable Unix sockets. Live servers and Redis Enterprise were outside the test scope.

## Behavior and coverage

| Area | Verified behavior |
|---|---|
| Queries | `서울 — 부산` matched the IDs and count for `서울 부산`. A query consisting of separators returned zero hits. We also covered `공부 … 시작`, `서울 \| —`, negation, optional terms, quotes, field scopes, parameters, VERBATIM, the default dialect and dialects 1–4. |
| Unicode | Middle dots, fullwidth parentheses, both wave marks and BOM separate tokens. The analyzer removes U+200C and U+200D only between Hangul syllables, preserves emoji sequences, handles composed and decomposed Hangul and highlights original byte spans. |
| Long tokens | A normalized document token over 1,024 bytes leaves a position gap. Other words, TAG and NUMERIC remain searchable. `서울 [long token] 부산` matches both terms but fails the exact phrase `"서울 부산"`. Oversized query terms still raise errors. |
| Invalid input | Malformed UTF-8, NUL, a field over 1 MiB or more than 65,536 positions in a document prevent indexing. The HASH survives. Updating the content can restore the index entry. Skipped tokens count toward the position limit. Stopwords do not. A query atom may produce at most 64 tokens. |
| Builds | Explicit UTF-8 made dictionary and selection output identical under ASCII, CP949 and UTF-8 on macOS. Windows was outside the test scope. Linux analyzer builds use strong stack protection, FORTIFY level 2, RELRO and immediate binding. Docker pins the Ubuntu 24.04 base digest and uses Ubuntu OpenSSL packages. |
| Loading and visibility | Ten attempts with a corrupt file within one second produced one actual failure and nine suppressed retries. A retry after 1.1 seconds and immediate recovery on atomic replacement worked. Loaded files stay resident. We checked prefix, infix, wildcard and fuzzy expansion and output from SPELLCHECK, EXPLAIN and PROFILE for hidden postings. |
| Optimization and compatibility | A 128-bit table classifies ASCII. Empty stopword lists bypass checks. Custom stopwords are filtered before dictionary lookup. The module checks the tokenizer version in the API and Korean RDB records. The dictionary still uses a heap buffer. |

For one document containing only `공부했다`, the queries `공부`, `공부하다`, `공부했다` and `공부*` returned one hit each. The wildcard `*공부하다*` returned zero because the lemma was absent from the original text.

- All 1,811 RediSearch unit tests passed, including 15 C, 1,573 C++, 6 coordinator C and 217 coordinator C++ cases.
- The bundled profile has 1,496 headwords, 8,183 keys and 69,765 bytes. The local profile has 12,000 headwords, 128,672 keys and 524,980 bytes. Each matched all 273 targets with zero false positives among 30 controls across 171 general and 132 domain inputs. This fixture does not measure general Korean accuracy.
- Each profile passed 2,000 concurrent scans, 50,000 bounded token inputs under ASan and UBSan, corrupt dictionary checks and comparisons of four KOA2 layouts with KOA1. Full dictionary loader fuzzing was outside scope.
- Disabled, eager and lazy modes, reuse by eight clients, 31 baseline languages and 32 languages including Korean on restore all passed. Within v2 the same mapping survived KOA2 → KOA1 → KOA2. Wrong mappings, the v1 library and v1 Korean snapshots were rejected.
- Both Linux ARM64 and emulated AMD64 analyzer packages passed checksum verification and installer checks after extraction. The Search module and Docker image were tested on ARM64 only. Packages contain the bundled dictionary.

## Performance and memory

The two builds used the same 12,000-headword KOA2 image, schema and 10,000 synthetic HASH records. Each of five rounds per build ran 1,000 operations per case. Values are medians of round percentiles including client and socket time. Timed searches returned the top ten. A separate check compared every matching ID and score, group counts and sums. Results matched on this fixture. We tested intended punctuation changes separately.

| Query | v1 p50 (µs) | v2 p50 (µs) | v1 p99 (µs) | v2 p99 (µs) |
|---|---:|---:|---:|---:|
| Unknown term | 76.54 | 79.96 | 110.17 | 119.33 |
| 학생 · 4,506 hits | 240.92 | 238.25 | 325.00 | 307.00 |
| 공부 · 1,143 hits | 137.96 | 139.04 | 184.21 | 186.33 |
| 학생 한국어 공부하다 · 1,082 hits | 239.25 | 234.50 | 321.71 | 300.08 |
| Count payments by city | 203.96 | 199.54 | 277.04 | 268.96 |
| Count all records by size | 527.37 | 525.46 | 769.83 | 812.25 |
| Sum payments by city | 205.33 | 199.92 | 275.58 | 264.12 |

- Both indexes used 8.2707 MiB. Index throughput fell 2.73% from 38,981 to 37,917 documents/s. Mixed throughput went from 5,738 to 5,625 operations/s with one client and from 12,844 to 12,444 with eight.
- A repeat with both servers running interleaved blocks of 250 operations for three cases, five rounds of 10,000 requests per case per build. The size grouping p99 rose 5.82% from 856.46 to 906.34 µs while p50 went from 538.09 to 536.09 µs. This query uses all documents without a Korean text predicate. The measurement cannot establish that tokenization caused the change. Unknown-term p99 reversed direction at 137.58 → 126.33 µs. The p99 for 공부 was 246.21 → 250.96 µs.
- Standalone timings are medians of per-batch means in seven randomized rounds with three batches each. Listed words up to five characters took 45.54 → 45.51 ns for the bundled profile and 81.51 → 81.85 ns for the local profile. Decomposed forms took 79.81 → 83.21 ns and 122.35 → 125.61 ns respectively.
- Retained v2 heap was 69,885 and 525,100 bytes respectively. Peaks were 75,869 and 573,100 bytes. The sample incurred no further allocations during next or normalize. In a separate ten-run lazy-load test, median first and subsequent index creation took 1.4725 / 0.1973 ms and 12.3488 / 0.2235 ms respectively.

## Migration and rollback

1. Keep the original v1 server, binaries, dictionary, settings and backups. Record the schema, options, prefixes, stopwords, synonyms and aliases. An old module may accept a v2 library through ABI 1. Avoid swapping the library alone. The installer rejects unversioned modules. Verify the active version at runtime as well.
2. Install both v2 components under a new path on a separate server with an empty data directory. Set absolute `search-ko-library` and `search-ko-dictionary` paths. Review the unstable feature setting. Before the first Korean index in lazy mode, the tokenizer version reads zero.
3. Transfer the original HASH data, preserving expiration times, binary fields and subsequent writes and deletions. Recreate the schema with `FT.CREATE ... LANGUAGE ko`. Omit `SKIPINITIALSCAN` for existing documents.
4. Check `search_ko_tokenizer_version=2` and the dictionary key count in `INFO search_ko`. Wait for `indexing=0` in `FT.INFO`. Verify `num_docs`, zero `hash_indexing_failures`, search IDs and aggregate counts. Inspect the new counters below.
5. Pause writes or synchronize remaining changes before switching client connections. To roll back, replay writes unique to v2 before switching back to v1. `FT.ALIASUPDATE` switches indexes on the same server only.

On an empty test server, wait for initial indexing before the two queries. Expect the ID `demo:1` and an aggregate count of one.

~~~redis
HSET demo:1 body "서울·부산"
HSET demo:2 body "공부했다"
FT.CREATE ko_v2 ON HASH PREFIX 1 demo: LANGUAGE ko SCHEMA body TEXT
INFO search_ko
FT.INFO ko_v2
FT.SEARCH ko_v2 "서울 — 부산" NOCONTENT DIALECT 2
FT.AGGREGATE ko_v2 "서울 부산" GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2
~~~

We exercised rejection of the v1 snapshot, extraction of two HASH records from the original server, v2 indexing, alias cutover and rollback within v2. Production cutover, TTL preservation, concurrent data synchronization, AOF, replication, clusters and JSON remain untested.

## Diagnostics and reproduction

The process counters `search_ko_skipped_tokens`, `search_ko_invalid_inputs` and `search_ko_limit_errors` in `INFO search_ko` track skipped tokens, invalid document inputs and hard limit errors. The boundary fixture produced 4, 4 and 2 respectively, with six indexing failures. `search_ko_load_failures` counts actual failures and `search_ko_load_suppressed` counts suppressed retries.

Follow the repository build instructions to prepare `KO_ARTIFACTS` with the patched and baseline modules and Redis binaries. We used Python 3.11 or later with redis-py. To exercise migration, set `KO_V1_MODULE` and `KO_V1_LIB` to absolute paths to the previous direct.so and libbanjeol.so.1. Migration is skipped without those files.

~~~sh
make PROFILE=bundled check compare sanitize
python3 -B tests/dictionary_encoding.py
python3 -B tests/redis_install.py
for suite in loading integration examples restore tokenizer_v2; do
  python3 -B "tests/$suite.py" || exit 1
done
~~~

Repeat with `PROFILE=local` if the additional source data is available. Performance scripts were `tests/tokenbench.py`, `tests/load_cost.py`, `tests/redis_perf.py` and `tests/interleave.py`.
