#define _POSIX_C_SOURCE 200809L
#include "ko_api.h"
#include <assert.h>
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e9 + t.tv_nsec;
}

int main(int argc, char **argv) {
  assert(argc >= 2);
  double start = now();
#ifdef DYNAMIC
  assert(argc == 3);
  void *handle = dlopen(argv[2], RTLD_LOCAL | RTLD_NOW);
  assert(handle);
  KoGetApi get = (KoGetApi)(uintptr_t)dlsym(handle, "ko_get_api_v1");
  assert(get);
  const KoApi *api = get();
#else
  const KoApi *api = ko_get_api_v1();
#endif
  double loaded = now();
  KoDictionary *dict = api->open(argv[1]);
  assert(dict);
  double ready = now();
  const char *words[] = {"공부",     "공부했다", "학교를",   "결제했어요", "좋았다", "예약한",
                         "강아지가", "공부방",   "검색하다", "사용했다",   "배송",   "서울역"};
  const size_t n = sizeof(words) / sizeof(*words);
  size_t total = 0;
  for (int i = 0; i < 1000000; ++i) {
    size_t cursor = 0;
    KoTerm t;
    const char *s = words[i % n];
    assert(api->next(dict, s, strlen(s), &cursor, 0, &t) == KO_TERM);
    total += t.length + t.lemma_len + t.pair_len;
  }
  printf("api_us=%.2f dict_ms=%.2f ns_per_token=%.2f checksum=%zu\n", (loaded - start) / 1e3,
         (ready - loaded) / 1e6, (now() - ready) / 1e6, total);
  api->close(dict);
#ifdef DYNAMIC
  dlclose(handle);
#endif
  return 0;
}
