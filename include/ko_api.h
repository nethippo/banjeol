#ifndef KO_API_H
#define KO_API_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#define KO_ABI 1u
#define KO_TOKENIZER_VERSION 2u
#define KO_TERM_MAX 1024u
#define KO_KEY_MAX 240u
#define KO_INPUT_MAX (1024u * 1024u)
#define KO_MAX_TOKENS 65536u
typedef struct KoDictionary KoDictionary;
typedef struct {
  size_t start, end; /* Original UTF-8 byte range, end exclusive. */
  size_t length, lemma_len, pair_len;
  const char *lemma, *pair; /* Borrowed until close. NULL for unlisted terms. */
  char surface[KO_TERM_MAX + 1];
} KoTerm;
enum { KO_END = 0, KO_TERM = 1, KO_INVALID = -1, KO_LIMIT = -2 };
typedef struct {
  uint32_t version;
  size_t size;
  KoDictionary *(*open)(const char *file);
  void (*close)(KoDictionary *dictionary);
  uint32_t (*fingerprint)(const KoDictionary *dictionary);
  /* Start cursor at zero, keep the input alive. Caller owns all output storage.
     In literal mode an already parsed query atom retains its ASCII separators.
     A KO_LIMIT from an oversized token advances the cursor to its raw end.
     Field size errors never advance it. KO_INVALID remains fatal. */
  int (*next)(const KoDictionary *dictionary, const char *input, size_t bytes, size_t *cursor,
              int literal, KoTerm *out);
  size_t (*span)(const char *input, size_t bytes);
  /* Optional v1 tail. Size includes all file headers. */
  void (*stats)(const KoDictionary *dictionary, size_t *entries, size_t *bytes);
  /* Optional v1 extension. Same token boundaries as next, no dictionary lookup. */
  int (*normalize)(const KoDictionary *dictionary, const char *input, size_t bytes, size_t *cursor,
                   int literal, KoTerm *out);
  /* Optional. Resolve a single normalized token from normalize(). */
  int (*resolve)(const KoDictionary *dictionary, const char *surface, size_t bytes, KoTerm *out);
  /* Token boundaries affect persisted postings independently of dictionary data. */
  uint32_t tokenizer_version;
} KoApi;
typedef const KoApi *(*KoGetApi)(void);
#if defined(__GNUC__)
__attribute__((visibility("default")))
#endif
const KoApi *
ko_get_api_v1(void);
#ifdef __cplusplus
}
#endif
#endif
