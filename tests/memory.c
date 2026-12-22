/* Linux test-only linker seam for allocation failure during dictionary load. */
#include "ko_api.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static int fail;
void *__real_malloc(size_t bytes);
void *__wrap_malloc(size_t bytes) {
  if (fail && bytes >= 1024) return NULL;
  return __real_malloc(bytes);
}

int main(int argc, char **argv) {
  assert(argc == 2);
  const KoApi *api = ko_get_api_v1();
  fail = 1;
  assert(!api->open(argv[1]));
  fail = 0;
  KoDictionary *dict = api->open(argv[1]);
  assert(dict);
  fail = 1;
  KoTerm term;
  size_t pos = 0;
  const char text[] = "결제했다";
  assert(api->next(dict, text, sizeof(text) - 1, &pos, 0, &term) == KO_TERM && term.lemma_len);
  api->close(dict);
  puts("Dictionary allocation failure, retry and scan passed");
}
