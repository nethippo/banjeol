#include "ko_api.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct KoDictionary {
  uint32_t count, checksum, image_size;
  unsigned char bytes[];
};
typedef const unsigned char *Bytes;

static uint32_t le32(Bytes p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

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
  free(d);
}

/* Validate every offset and reference before publishing the immutable image. */
static KoDictionary *open_dict(const char *file) {
  if (!file) return NULL;
  FILE *fp = fopen(file, "rb");
  if (!fp) return NULL;
  unsigned char header[16];
  KoDictionary *d = NULL;
  if (fread(header, 1, 16, fp) != 16 || memcmp(header, "KOA1", 4)) goto fail;
  uint32_t count = le32(header + 4), size = le32(header + 8);
  if (!count || count > size / 14 || size > 256u * 1024 * 1024) goto fail;
  d = malloc(sizeof(*d) + size);
  if (!d) goto fail;
  d->count = count;
  d->image_size = size + 16;
  d->checksum = le32(header + 12);
  if (fread(d->bytes, 1, size, fp) != size || fgetc(fp) != EOF || ferror(fp)) goto fail;
  uint32_t hash = 2166136261u;
  for (uint32_t i = 0; i < size; ++i) hash = (hash ^ d->bytes[i]) * 16777619u;
  if (hash != d->checksum) goto fail;
  uint32_t off = 0, limit = size - 4 * count;
  for (uint32_t i = 0; i < count; ++i) {
    if (le32(d->bytes + 4 * i) != off || limit - off < 9) goto fail;
    Bytes p = record(d, i);
    uint32_t alt = le32(p + 4);
    if (le32(p) >= count || (alt != UINT32_MAX && alt >= count) || !p[8] || p[8] > KO_KEY_MAX ||
        p[8] % 3 || p[8] > limit - off - 9)
      goto fail;
    for (size_t j = 9; j < 9u + p[8]; j += 3) {
      if (p[j] < 0xea || p[j] > 0xed || (p[j + 1] & 0xc0) != 0x80 || (p[j + 2] & 0xc0) != 0x80)
        goto fail;
      unsigned cp = ((p[j] & 15) << 12) | ((p[j + 1] & 63) << 6) | (p[j + 2] & 63);
      if (cp < 0xac00 || cp > 0xd7a3) goto fail;
    }
    if (i && compare((const char *)p + 9, p[8], record(d, i - 1)) <= 0) goto fail;
    off += 9 + p[8];
  }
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
  if (cp < 128)
    return !literal &&
           (cp <= 32 || cp == 127 || strchr(",./<>?;:'\"[]{}|+=~!@#$%^&*()-`\\", (int)cp) != NULL);
  return cp == 0x85 || cp == 0xa0 || cp == 0x1680 || (cp >= 0x2000 && cp <= 0x200b) ||
         (cp >= 0x2010 && cp <= 0x2029) || cp == 0x202f || cp == 0x205f || cp == 0x3000 ||
         cp == 0x3001 || cp == 0x3002 || (cp >= 0x3008 && cp <= 0x3011) || cp == 0xff01 ||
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
  if (out->length > KO_KEY_MAX || out->length % 3 || (unsigned char)out->surface[0] < 0xea) return;
  uint32_t lo = 0, hi = d->count;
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

static int next(const KoDictionary *d, const char *input, size_t n, size_t *cursor, int literal,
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
    if (len + (size_t)width > KO_TERM_MAX) return KO_LIMIT;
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
  if (!len) return KO_END;
  lookup(d, out);
  return KO_TERM;
}

static void stats(const KoDictionary *d, size_t *entries, size_t *bytes) {
  *entries = d->count;
  *bytes = d->image_size;
}

const KoApi *ko_get_api_v1(void) {
  static const KoApi api = {KO_ABI,      sizeof(KoApi), open_dict, release,
                            fingerprint, next,          span,      stats};
  return &api;
}
