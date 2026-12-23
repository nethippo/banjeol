/* GNU ld --wrap counts requested dictionary heap bytes, excluding libc internals
   and the test header. Each process exercises one image. */
#include "ko_api.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void __real_free(void *);

typedef union {
  max_align_t alignment;
  size_t size;
} Header;

static size_t live, peak, calls, fail_at;

static void *account(Header *p, size_t previous, size_t size) {
  if (!p) return NULL;
  p->size = size;
  live = live - previous + size;
  if (peak < live) peak = live;
  return p + 1;
}

void *__wrap_malloc(size_t n) {
  if (++calls == fail_at || n > SIZE_MAX - sizeof(Header)) return NULL;
  return account(__real_malloc(sizeof(Header) + n), 0, n);
}

void *__wrap_calloc(size_t count, size_t n) {
  if (++calls == fail_at || (count && n > (SIZE_MAX - sizeof(Header)) / count)) return NULL;
  return account(__real_calloc(1, sizeof(Header) + count * n), 0, count * n);
}

void __wrap_free(void *ptr) {
  if (!ptr) return;
  Header *p = (Header *)ptr - 1;
  assert(live >= p->size);
  live -= p->size;
  __real_free(p);
}

void *__wrap_realloc(void *ptr, size_t n) {
  if (++calls == fail_at || n > SIZE_MAX - sizeof(Header)) return NULL;
  if (ptr && !n) {
    __wrap_free(ptr);
    return NULL;
  }
  Header *p = ptr ? (Header *)ptr - 1 : NULL;
  size_t previous = p ? p->size : 0;
  return account(__real_realloc(p, sizeof(Header) + n), previous, n);
}

int main(int argc, char **argv) {
  assert(argc == 2);
  const KoApi *api = ko_get_api_v1();
  KoDictionary *dict = api->open(argv[1]);
  assert(dict && live && calls >= 2);
  size_t retained = live, open_peak = peak, open_calls = calls;
  api->close(dict);
  assert(!live && calls == open_calls);

  /* Fail each allocation in turn, including the temporary validation table. */
  for (fail_at = 1; fail_at <= open_calls; ++fail_at) {
    calls = 0;
    assert(!api->open(argv[1]));
    assert(!live && calls == fail_at);
  }
  fail_at = calls = peak = 0;
  dict = api->open(argv[1]);
  assert(dict && live == retained && peak == open_peak && calls == open_calls);

  const char text[] = "결제했다 힣힣힣힣 Redis 공부";
  KoTerm term;
  for (int plain = 0; plain <= 1; ++plain) {
    calls = 0;
    size_t pos = 0;
    int result, tokens = 0;
    do {
      result = (plain ? api->normalize : api->next)(dict, text, sizeof(text) - 1, &pos, 0, &term);
      if (result == KO_TERM) {
        if (!tokens && !plain) assert(term.lemma_len);
        if (plain) assert(!term.lemma && !term.pair && !term.lemma_len && !term.pair_len);
        if (plain) {
          KoTerm resolved;
          assert(api->resolve(dict, term.surface, term.length, &resolved) == KO_TERM);
          if (!tokens) assert(resolved.lemma_len);
        }
        ++tokens;
      }
    } while (result == KO_TERM);
    assert(result == KO_END && tokens == 4 && calls == 0 && live == retained);
  }
  api->close(dict);
  assert(!live && !calls);
  printf("%s open_bytes=%zu peak_bytes=%zu open_allocs=%zu failure_cases=%zu "
         "next_allocs=0 normalize_allocs=0 close_allocs=0 closed_bytes=%zu\n",
         argv[1], retained, open_peak, open_calls, open_calls, live);
}
