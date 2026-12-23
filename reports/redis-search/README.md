# Korean full-text search with Banjeol

[English guide](../../README.en.md) · [한국어 안내](../../README.md) · [Download this report (PDF)](banjeol-redis-search-en.pdf) · [Vector search paper (PDF)](../korean-retrieval/banjeol-retrieval-en.pdf)

**A search for 공부 (study) found the noun, a form with a particle, and a past-tense verb.** The prefix query also returned 공부방 (study room). Across 19 curated word families, both Banjeol dictionaries retrieved all 273 intended forms without returning any controls. This measures behavior on the project's regression cases. Accuracy on unseen text remains open.

## 1. What a user sees

The [four-document exercise](../../README.en.md#index-four-documents) ran in four isolated containers. We paired each analyzer version (KOA1 and KOA2) with each dictionary (bundled and local). The table shows the common result for each query. The numbers are the suffixes of the Redis keys, independent of rank.

| Query on `@body` | Document IDs | What matched |
|---|---|---|
| `공부` | 1, 2, 4 | 공부했다 (studied), 공부를 (study + object particle), 공부 (study) |
| `공부하다` or `공부했다` | 1, 2, 4 | The same family, queried through a verb |
| `공부` with `VERBATIM` | 4 | Only the standalone token |
| `공부*` | 1, 2, 3, 4 | The prefix includes 공부방 (study room) |

```redis
FT.SEARCH bj:demo "@body:공부" LANGUAGE ko NOCONTENT DIALECT 2
FT.AGGREGATE bj:demo "@body:공부하다" LANGUAGE korean GROUPBY 1 @category REDUCE COUNT 0 AS n SORTBY 2 @n DESC DIALECT 2
```

The aggregate grouped the same three documents into 학습 (learning, 2) and 메모 (note, 1). Highlighting reproduced `학생이 한국어를 <b>공부했다</b>`. Each server loaded its dictionary exactly once when the Korean index was created. All four reported zero load failures.

## 2. Where prefix matching overreaches

We rechecked the stored [integration test](../../tests/integration.py) results for [171 general](../../tests/raw-inputs.tsv) and [132 domain](../../tests/domain-inputs.tsv) single-word documents. Each of the [19 families](../../data/pairs.txt) has one noun query. The labels specify 273 target forms, 29 negative controls and one ambiguous case, 연구가 (researcher, or research with a subject particle). The last column keeps that case separate.

| Method | Target hits / 273 | Extra hits | Ambiguous hits |
|---|---:|---:|---:|
| Unpatched module, noun query | 19 | 0 | 0 |
| Three synonyms per family | 57 | 0 | 0 |
| Noun prefix | 273 | 21 | 1 |
| All labeled forms as synonyms | 273 | 0 | 0 |
| Banjeol, bundled dictionary | **273** | **0** | **0** |
| Banjeol, local dictionary | **273** | **0** | **0** |

The first four rows use the unpatched module with `LANGUAGE english`. The small synonym list uses the noun and its `하다` and `했다` forms. The exhaustive list takes every positive form directly from the expected answers. It shows what maintaining a complete synonym list can achieve on this fixed set.

For each Banjeol profile, the test also issued all **273 reverse queries**. Each form retrieved its expected family, and `FT.AGGREGATE` counts agreed with `FT.SEARCH`. The two profiles cover the same reviewed pairs. The larger dictionary may behave differently outside this set.

## 3. Memory and latency

The [KOA2 study](https://github.com/nethippo/banjeol/blob/930bd1d02c362af20997ab05c70be86dcbbfd88e/reports/koa2/README.md) compared [KOA1](https://github.com/nethippo/banjeol/tree/927a5c5b11e8a5a968a1428bbaa14aaaaee32eb2) with [KOA2 shared](https://github.com/nethippo/banjeol/tree/930bd1d02c362af20997ab05c70be86dcbbfd88e). Both use Banjeol with the same 12,000 headwords and 128,672 lookup keys. The library code and dictionary format changed together.

| Measurement | KOA1 | KOA2 shared |
|---|---:|---:|
| Dictionary file, bytes | 3,317,139 | 524,980 |
| Standalone dictionary PSS increase, KiB | 3,240 | 516 |
| Known words of up to five syllables, ns/token | 193.91 | 75.73 |
| Dictionary open, ms | 4.499 | 4.692 |
| First Korean index creation, ms | 6.562 | 5.778 |
| Ingestion, documents/s | 30,206 | 36,998 |
| Search index, MiB | 8.271 | 8.271 |
| Client p99 for 공부, initial five runs, µs | 247.54 | 274.12 |
| Client p99 for 공부, 12 isolated pairs, µs | 227.98 | 230.11 |

**The dictionary shrank by 84.2%.** The standalone analyzer processed known words faster, while dictionary opening took 4.3% longer. The initial search p99 increased. In the isolated follow-up, 3 of 12 pairs were more than 5% slower with KOA2. The data do not establish a consistent improvement in end-to-end search latency.

- **Analyzer.** On macOS ARM64 with Apple Clang and `-Os`, we used the median of 15 batch means across 110,126 known inputs. Opening time is the median of 35 processes without flushing the file cache. Linux proportional set size (PSS) measures the change after opening the dictionary, with the library already loaded, across nine processes.
- **Redis.** Ubuntu 24.04 ARM64, Redis 8.9.241, RediSearch `024cf2f51` with the patch and redis-py 8.2.1 over local Unix sockets. The workload used 10,000 synthetic HASH documents with bodies from 128 to 2,048 bytes. Each of five runs recorded 10,000 requests per query after warm-up. The follow-up alternated blocks of 250 requests between fresh server pairs.
- **Result parity.** Both versions returned 1,143 matches for 공부 and 1,082 for 학생 한국어 공부하다. Grouping 결제 (payment) by city returned eight groups. The benchmark checked IDs, scores and aggregate values. The physical order of ties can vary.

## 4. What changes in vector search?

The [separate English paper](../korean-retrieval/banjeol-retrieval-en.pdf) evaluated 68 complete sentences and 32 queries across 16 intents. The application sent text to OpenAI `text-embedding-3-small` and indexed 1,536-dimensional vectors using HNSW and cosine distance.

| Embedding input | Relevant at rank 1 | Recall@5 | nDCG@5 |
|---|---:|---:|---:|
| A · Original text, stock Redis | 24/32 | 86.46% | 0.8058 |
| B · Same vectors, Banjeol server | 24/32 | 86.46% | 0.8058 |
| C · Replace recognized forms with lemmas | 25/32 | 87.50% | 0.8194 |
| Append lemmas to queries only | 27/32 | 89.32% | 0.8586 |
| D · Append lemmas to documents and queries | 27/32 | 89.84% | 0.8667 |

A and B returned the same top-five order on all 32 queries. **B and D differed because the application changed the embedding inputs.** Mean cosine distance to relevant sentences fell from 0.5086 to 0.4708. The average distance across all sentence pairs rose from 0.738332 to 0.746960. Lower distance across arbitrary pairs is a poor proxy for finding relevant results.

The query-only variant matched D at rank 1 by count. The 95% intent bootstrap interval for the additional nDCG@5 gain from expanding documents was −0.0316 to +0.0483. This small sample leaves the benefit of re-embedding documents uncertain. See the [relevance labels](../korean-retrieval/relevance.csv) and [LaTeX source](../korean-retrieval/banjeol-retrieval-en.tex).

## Reproduce the checks

1. Follow the [build and test instructions](../../README.en.md#build-the-server) using `PROFILE=bundled`. Run the [demo](../../README.en.md#search-in-redis) on an empty instance.
2. With `KO_ARTIFACTS` configured, run `python3 -B tests/integration.py`. Sum the two datasets per method in `build/quality.json`. The extended dictionary requires separate local data. Its inputs are excluded from this repository.
3. See the [benchmark procedure and scripts](https://github.com/nethippo/banjeol/blob/930bd1d02c362af20997ab05c70be86dcbbfd88e/reports/koa2/README.md) for the earlier performance runs. Test representative documents and concurrency before deployment. The [known limitations](../../REPORT.md) include an unresolved ranking variation during concurrent initial indexing.

All lexical measurements here cover a single Redis node and in-memory HASH documents. The example runs, regression cases, timing study and vector evaluation use separate datasets.
