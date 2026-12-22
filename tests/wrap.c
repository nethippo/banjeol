/* Test-only GNU ld --wrap counters. The shipped module does not contain them. */
#include "libstemmer.h"
#include <stdio.h>
struct sb_stemmer *__real_sb_stemmer_new(const char *, const char *);
const sb_symbol *__real_sb_stemmer_stem(struct sb_stemmer *, const sb_symbol *, int);

struct sb_stemmer *__wrap_sb_stemmer_new(const char *name, const char *encoding) {
  fprintf(stderr, "CALL_NEW %s\n", name ? name : "(null)");
  return __real_sb_stemmer_new(name, encoding);
}

const sb_symbol *__wrap_sb_stemmer_stem(struct sb_stemmer *s, const sb_symbol *word, int n) {
  fputs("CALL_STEM\n", stderr);
  return __real_sb_stemmer_stem(s, word, n);
}
