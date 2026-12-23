/* One fresh process for one analyzer and one corpus, driven by tokenbench.py. */
#define _POSIX_C_SOURCE 200809L
#include "ko_api.h"
#include <dlfcn.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

typedef struct {
  const char *bytes;
  size_t length;
} Item;

static uint64_t now(void) {
  struct timespec t;
  if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
  return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}

static void require(int ok, const char *message) {
  if (!ok) {
    fprintf(stderr, "tokenbench: %s\n", message);
    exit(1);
  }
}

int main(int argc, char **argv) {
  require(argc == 6, "expected library dictionary corpus minimum_items batches");
  size_t minimum = strtoul(argv[4], NULL, 10);
  int batches = atoi(argv[5]);
  require(minimum && minimum <= 100000000 && batches > 0 && batches <= 1000, "invalid run size");

  /* Native-endian transfer from Python. Read all strings before starting the clock. */
  FILE *f = fopen(argv[3], "rb");
  require(f != NULL, "missing corpus");
  uint32_t n, bytes;
  require(fread(&n, sizeof(n), 1, f) && n && n <= 10000000, "invalid corpus count");
  require(fread(&bytes, sizeof(bytes), 1, f) && bytes && bytes <= 256u * 1024 * 1024,
          "invalid corpus size");
  Item *items = calloc(n, sizeof(*items));
  char *pool = malloc(bytes);
  require(items && pool, "out of memory");
  size_t offset = 0;
  for (size_t i = 0; i < n; ++i) {
    uint32_t length;
    require(fread(&length, sizeof(length), 1, f) && length && length <= bytes - offset,
            "invalid item length");
    items[i] = (Item){pool + offset, length};
    offset += length;
  }
  require(offset == bytes && fread(pool, 1, bytes, f) == bytes && fgetc(f) == EOF && !ferror(f),
          "invalid corpus data");
  fclose(f);

  uint64_t start = now();
  void *h = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!h) {
    fprintf(stderr, "%s\n", dlerror());
    return 1;
  }
  KoGetApi get = (KoGetApi)(uintptr_t)dlsym(h, "ko_get_api_v1");
  require(get != NULL, "missing API");
  const KoApi *api = get();
  require(api && api->version == KO_ABI && api->size >= offsetof(KoApi, stats) &&
              api->open && api->next && api->close && api->fingerprint, "bad ABI");
  uint64_t loaded = now();
  KoDictionary *dict = api->open(argv[2]);
  uint64_t ready = now();
  require(dict != NULL, "cannot open dictionary");

  size_t passes = (minimum + n - 1) / n;
  uint64_t tokens = 0, hits = 0, consumed = 0;
  printf("{\"dlopen_us\":%.3f,\"open_ms\":%.6f,\"fingerprint\":%" PRIu32 ",\"ns\":[",
         (loaded - start) / 1e3, (ready - loaded) / 1e6, api->fingerprint(dict));
  for (int i = -1; i < batches; ++i) {
    uint64_t count = 0, listed = 0, sum = 0;
    KoTerm term;
    uint64_t before = now();
    for (size_t j = 0; j < passes; ++j) {
      for (size_t k = 0; k < n; ++k) {
        size_t pos = 0;
        while (pos < items[k].length) {
          int rc = api->next(dict, items[k].bytes, items[k].length, &pos, 0, &term);
          if (rc == KO_END) break;
          if (rc != KO_TERM) abort();
          sum += term.length + term.pair_len + term.lemma_len;
          listed += term.lemma_len > 0;
          ++count;
        }
      }
    }
    uint64_t elapsed = now() - before;
    if (i < 0) continue; /* Warm-up. */
    require(count > 0, "empty token batch");
    tokens += count;
    hits += listed;
    consumed += sum;
    printf("%s%.3f", i ? "," : "", (double)elapsed / count);
  }
  printf("],\"tokens\":%" PRIu64 ",\"hits\":%" PRIu64 ",\"output_bytes\":%" PRIu64 "}\n",
         tokens, hits, consumed);
  api->close(dict);
  dlclose(h);
  free(pool);
  free(items);
  return 0;
}
