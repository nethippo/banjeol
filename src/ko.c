#include "ko_api.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef const unsigned char *Bytes;
enum { IMAGE_LIMIT = 256u * 1024 * 1024 };
struct KoDictionary {
  uint32_t layout, width, nh, ng, ns, nr, nl, np;
  Bytes aliases, heads, text, dir, groups, patterns, links, rows, suffixes, tails;
  uint32_t *ranges;
  uint32_t count, checksum, image_size;
  unsigned char bytes[];
};

static uint32_t le32(Bytes p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

#include "compact.h"

static int compare(const char *s, size_t n, Bytes row) {
  size_t m = row[8];
  int r = memcmp(s, row + 9, n < m ? n : m);
  return r ? r : (n > m) - (n < m);
}

static Bytes record(const KoDictionary *d, uint32_t i) {
  return d->bytes + 4 * d->count + le32(d->bytes + 4 * i);
}

static uint32_t fingerprint(const KoDictionary *d) {
  return d->checksum;
}
static void release(KoDictionary *d) {
  if (d) free(d->ranges);
  free(d);
}

/* Validate every offset and reference before publishing the immutable image. */
static KoDictionary *open_dict(const char *file) {
  if (!file) return NULL;
  FILE *fp = fopen(file, "rb");
  if (!fp) return NULL;
  unsigned char header[16];
  KoDictionary *d = NULL;
  if (fread(header, 1, 16, fp) != 16) goto fail;
  int compact = !memcmp(header, "KOA2", 4);
  if (!compact && memcmp(header, "KOA1", 4)) goto fail;
  uint32_t count = le32(header + 4), size = le32(header + 8);
  if (!count || size > IMAGE_LIMIT ||
      (compact ? (size < 48 || count > IMAGE_LIMIT / 16) : count > size / 14)) goto fail;
  d = malloc(sizeof(*d) + size);
  if (!d) goto fail;
  *d = (KoDictionary){.count = count};
  d->image_size = size + 16;
  d->checksum = le32(header + 12);
  if (fread(d->bytes, 1, size, fp) != size || fgetc(fp) != EOF || ferror(fp)) goto fail;
  uint32_t hash = 2166136261u;
  for (uint32_t i = 0; i < size; ++i) hash = (hash ^ d->bytes[i]) * 16777619u;
  if (hash != d->checksum) goto fail;
  if (compact) {
    if (!validate_compact(d, size)) goto fail;
    fclose(fp);
    return d;
  }
  d->ranges = malloc(sizeof(uint32_t) * (SYLLABLES + 1));
  if (!d->ranges) goto fail;
  unsigned first = 0;
  uint32_t off = 0, limit = size - 4 * count;
  for (uint32_t i = 0; i < count; ++i) {
    if (le32(d->bytes + 4 * i) != off || limit - off < 9) goto fail;
    Bytes p = record(d, i);
    uint32_t alt = le32(p + 4);
    if (le32(p) >= count || (alt != UINT32_MAX && alt >= count) || !p[8] || p[8] > KO_KEY_MAX ||
        p[8] % 3 || p[8] > limit - off - 9)
      goto fail;
    if (!valid(p + 9, p[8])) goto fail;
    unsigned id = syllable(p + 9);
    while (first <= id) d->ranges[first++] = i;
    if (i && compare((const char *)p + 9, p[8], record(d, i - 1)) <= 0) goto fail;
    off += 9 + p[8];
  }
  while (first <= SYLLABLES) d->ranges[first++] = count;
  if (off != limit) goto fail;
  for (uint32_t i = 0; i < count; ++i) {
    Bytes row = record(d, i), lemma = record(d, le32(row));
    uint32_t alt = le32(row + 4);
    if (le32(lemma) != le32(row) || le32(lemma + 4) != alt) goto fail;
    if (alt != UINT32_MAX) {
      Bytes other = record(d, alt);
      if (alt == le32(row) || le32(other) != alt || le32(other + 4) != le32(row)) goto fail;
    }
  }
  fclose(fp);
  return d;
fail:
  fclose(fp);
  release(d);
  return NULL;
}

/* Strict UTF-8. Embedded NUL would truncate downstream C strings. */
static int decode(Bytes s, size_t n, uint32_t *cp) {
  if (!n || !*s) return 0;
  unsigned b = s[0];
  if (b < 128) {
    *cp = b;
    return 1;
  }
  if (b < 0xc2 || b > 0xf4) return 0;
  unsigned len = b < 0xe0 ? 2 : b < 0xf0 ? 3 : 4;
  if (len > n) return 0;
  unsigned value = b & (0x7f >> len);
  for (unsigned i = 1; i < len; i++) {
    if ((s[i] & 0xc0) != 0x80) return 0;
    value = (value << 6) | (s[i] & 63);
  }
  if ((len == 3 && value < 0x800) || (len == 4 && value < 0x10000) ||
      (value >= 0xd800 && value <= 0xdfff) || value > 0x10ffff)
    return 0;
  *cp = value;
  return (int)len;
}

static int separator(unsigned cp, int literal) {
  if (cp < 128) {
    /* Controls, space, DEL and ASCII punctuation except underscore. */
    static const uint64_t bits[] = {UINT64_C(0xfc00ffffffffffff), UINT64_C(0xf800000178000001)};
    return !literal && ((bits[cp >> 6] >> (cp & 63)) & 1);
  }
  return cp == 0x85 || cp == 0xa0 || cp == 0xb7 || cp == 0x1680 || (cp >= 0x2000 && cp <= 0x200b) ||
         (cp >= 0x2010 && cp <= 0x2029) || cp == 0x202f || cp == 0x205f || cp == 0x3000 ||
         cp == 0x3001 || cp == 0x3002 || (cp >= 0x3008 && cp <= 0x3011) || cp == 0xff01 ||
         cp == 0x301c || cp == 0xfeff || cp == 0xff08 || cp == 0xff09 || cp == 0xff5e ||
         cp == 0xff0c || cp == 0xff0e || cp == 0xff1a || cp == 0xff1b || cp == 0xff1f;
}

static size_t span(const char *s, size_t n) {
  size_t at = 0;
  while (at < n) {
    uint32_t cp;
    int width = decode((Bytes)s + at, n - at, &cp);
    if (!width || separator(cp, 0)) break;
    at += (size_t)width;
  }
  return at;
}

static void lookup(const KoDictionary *d, KoTerm *out) {
  if (!out->length || out->length > KO_KEY_MAX || out->length % 3) return;
  unsigned f = syllable((Bytes)out->surface);
  if (f >= SYLLABLES) return;
  if (d->layout) {
    compact_lookup(d, f, out);
    return;
  }
  uint32_t lo = d->ranges[f], hi = d->ranges[f + 1];
  while (lo < hi) {
    uint32_t mid = lo + (hi - lo) / 2;
    Bytes p = record(d, mid);
    int delta = compare(out->surface, out->length, p);
    if (delta < 0)
      hi = mid;
    else if (delta > 0)
      lo = mid + 1;
    else {
      Bytes r = record(d, le32(p));
      out->lemma = (const char *)r + 9;
      out->lemma_len = r[8];
      uint32_t alt = le32(p + 4);
      if (alt != UINT32_MAX) {
        r = record(d, alt);
        out->pair = (const char *)r + 9;
        out->pair_len = r[8];
      }
      break;
    }
  }
}

/* Validate the entire skipped tail. Never resume midway through a UTF-8 sequence
   or silently discard a malformed byte after the token length threshold. */
static int oversized(Bytes s, size_t n, size_t at, size_t *cursor, int literal) {
  while (at < n) {
    uint32_t cp;
    int width = decode(s + at, n - at, &cp);
    if (!width) return KO_INVALID;
    if (separator(cp, literal)) break;
    at += (size_t)width;
  }
  *cursor = at;
  return KO_LIMIT;
}

/* Remove a joiner only between Hangul syllables. Keep original byte positions
   for highlights. Modern decomposed syllables begin with a leading jamo. */
static int joins_hangul(const KoTerm *out, size_t len, Bytes tail, size_t remaining) {
  if (len < 3 || syllable((Bytes)out->surface + len - 3) >= SYLLABLES) return 0;
  uint32_t cp;
  if (decode(tail, remaining, &cp) != 3) return 0;
  if (cp >= 0xac00 && cp <= 0xd7a3) return 1;
  return cp >= 0x1100 && cp <= 0x1112 && decode(tail + 3, remaining - 3, &cp) == 3 &&
         cp >= 0x1161 && cp <= 0x1175;
}

static int normalize(const KoDictionary *d, const char *input, size_t n, size_t *cursor, int literal,
                KoTerm *out) {
  if (!d || !input || !cursor || !out || *cursor > n) return KO_INVALID;
  if (n > KO_INPUT_MAX) return KO_LIMIT;
  size_t at = *cursor, len = 0;
  out->start = at;
  out->lemma = NULL;
  out->pair = NULL;
  out->lemma_len = out->pair_len = 0;
  Bytes s = (Bytes)input;
  while (at < n) {
    /* Leave LV + trailing jamo to the composing path. */
    if (n - at >= 3 && syllable(s + at) < SYLLABLES && (n - at == 3 || s[at + 3] != 0xe1)) {
      if (len + 3 > KO_TERM_MAX) return oversized(s, n, at, cursor, literal);
      memcpy(out->surface + len, s + at, 3);
      len += 3;
      at += 3;
      continue;
    }
    unsigned ch = s[at];
    if ((ch | 32u) - 'a' <= 25 || ch - '0' <= 9 || ch == '_') {
      if (len == KO_TERM_MAX) return oversized(s, n, at, cursor, literal);
      out->surface[len++] = (char)(ch >= 'A' && ch <= 'Z' ? ch + 32 : ch);
      ++at;
      continue;
    }
    uint32_t cp, nextcp;
    int width = decode(s + at, n - at, &cp);
    if (!width) return KO_INVALID;
    if (separator(cp, literal)) {
      if (len) break;
      at += (size_t)width;
      out->start = at;
      continue;
    }
    size_t start = at;
    at += (size_t)width;
    if ((cp == 0x200c || cp == 0x200d) && joins_hangul(out, len, s + at, n - at)) continue;
    /* Compose modern Hangul L+V(+T), including a precomposed LV followed by T. */
    if (cp >= 0x1100 && cp <= 0x1112 && decode(s + at, n - at, &nextcp) == 3 && nextcp >= 0x1161 &&
        nextcp <= 0x1175) {
      cp = 0xac00 + ((cp - 0x1100) * 21 + nextcp - 0x1161) * 28;
      at += 3;
    }
    if (cp >= 0xac00 && cp <= 0xd7a3 && (cp - 0xac00) % 28 == 0 &&
        decode(s + at, n - at, &nextcp) == 3 && nextcp >= 0x11a8 && nextcp <= 0x11c2) {
      cp += nextcp - 0x11a7;
      at += 3;
    }
    if (len + (size_t)width > KO_TERM_MAX) return oversized(s, n, at, cursor, literal);
    if (at - start > 3 && width == 3) {
      out->surface[len++] = (char)(0xe0 | (cp >> 12));
      out->surface[len++] = (char)(0x80 | ((cp >> 6) & 63));
      out->surface[len++] = (char)(0x80 | (cp & 63));
    } else if (cp >= 'A' && cp <= 'Z') {
      out->surface[len++] = (char)(cp + 32);
    } else {
      memcpy(out->surface + len, s + start, (size_t)width);
      len += (size_t)width;
    }
  }
  out->surface[len] = 0;
  out->length = len;
  out->end = *cursor = at;
  return len ? KO_TERM : KO_END;
}

static int resolve(const KoDictionary *d, const char *input, size_t n, KoTerm *out) {
  if (!d || !input || !out || !n) return KO_INVALID;
  if (n > KO_TERM_MAX) return KO_LIMIT;
  out->start = 0;
  out->end = out->length = n;
  out->lemma = out->pair = NULL;
  out->lemma_len = out->pair_len = 0;
  if (input != out->surface) memmove(out->surface, input, n);
  out->surface[n] = 0;
  lookup(d, out);
  return KO_TERM;
}

static int next(const KoDictionary *d, const char *input, size_t n, size_t *cursor, int literal,
                KoTerm *out) {
  int status = normalize(d, input, n, cursor, literal, out);
  if (status == KO_TERM) lookup(d, out);
  return status;
}

static void stats(const KoDictionary *d, size_t *entries, size_t *bytes) {
  *entries = d->count;
  *bytes = d->image_size;
}

const KoApi *ko_get_api_v1(void) {
  static const KoApi api = {KO_ABI,      sizeof(KoApi), open_dict, release,
                            fingerprint, next,          span,      stats, normalize, resolve,
                            KO_TOKENIZER_VERSION};
  return &api;
}
