#include "ko_api.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
int main(int argc, char **argv) {
  assert(argc == 2);
  const KoApi *api = ko_get_api_v1();
  KoDictionary *dict = api->open(argv[1]);
  assert(dict);
  char s[4096];
  for (int i = 0; i < 50000; i++) {
    size_t n = rand() % sizeof(s);
    if (i % 2) {
      for (size_t j = 0; j < n; j++) s[j] = (char)rand();
    } else {
      const char *text = "공부했다 학생이,한글\n각 123";
      size_t width = strlen(text);
      for (size_t j = 0; j < n; j++) s[j] = text[j % width];
    }
    size_t at = 0;
    KoTerm t;
    for (;;) {
      size_t before = at;
      int rc = api->next(dict, s, n, &at, 0, &t);
      if (rc == KO_LIMIT) {
        assert(at > before && at <= n);
        continue;
      }
      if (rc != KO_TERM) break;
      assert(t.start < t.end && t.end == at && at <= n);
      assert(t.length <= KO_TERM_MAX && t.surface[t.length] == 0);
      assert(api->span(s + t.start, n - t.start) == t.end - t.start);
    }
  }
  api->close(dict);
  puts("50000 bounded buffers passed");
}
