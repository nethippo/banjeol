/* KOA2. All offsets are relative to their own section. Unaligned little
 * endian fields are decoded from bytes, never cast to host structs. */
enum { RAW = 1, PACKED, SUFFIX, SHARED };
enum { SYLLABLES = 11172, NONE = 65535, MAX_WIDTH = KO_KEY_MAX / 3 };

static uint32_t le16(Bytes p) { return p[0] | ((uint32_t)p[1] << 8); }

/* Return an out-of-range index on invalid or non-Hangul input. */
static unsigned syllable(Bytes p) {
  if (p[0] < 0xea || p[0] > 0xed || (p[1] & 192) != 128 || (p[2] & 192) != 128) return NONE;
  return (((p[0] & 15u) << 12) | ((p[1] & 63u) << 6) | (p[2] & 63u)) - 0xac00u;
}

static void encode(unsigned char *p, unsigned id) {
  unsigned cp = id + 0xac00;
  p[0] = 224 | (cp >> 12);
  p[1] = 128 | ((cp >> 6) & 63);
  p[2] = 128 | (cp & 63);
}

static int valid(Bytes data, size_t len) {
  if (len % 3 || len > KO_KEY_MAX) return 0;
  for (size_t i = 0; i < len; i += 3)
    if (syllable(data + i) >= SYLLABLES) return 0;
  return 1;
}

static int order(Bytes a, size_t n, Bytes b, size_t m) {
  int r = memcmp(a, b, n < m ? n : m);
  return r ? r : (n > m) - (n < m);
}

static unsigned bucket_lookup(const KoDictionary *d, unsigned first, Bytes key, unsigned n) {
  unsigned group = le16(d->dir + first * 2);
  if (group == NONE) return NONE;
  Bytes bounds = d->groups + 4 * (group * (d->width + 1) + n / 3);
  unsigned start = le32(bounds), end = le32(bounds + 4);
  if (start == end) return NONE;
  unsigned char packed[MAX_WIDTH * 2];
  if (d->layout == PACKED) {
    unsigned j = 0;
    for (unsigned i = 0; i < n; i += 3) {
      unsigned id = syllable(key + i);
      if (id >= SYLLABLES) return NONE;
      packed[j++] = id >> 8;
      packed[j++] = id & 255;
    }
    key = packed;
    n = j;
  }
  unsigned stride = n + 2;
  Bytes rows = d->rows + start;
  unsigned lo = 0, hi = (end - start) / stride;
  while (lo < hi) {
    unsigned mid = (lo + hi) / 2;
    Bytes p = rows + mid * stride;
    int delta = memcmp(key, p, n);
    if (!delta) return le16(p + n);
    if (delta < 0)
      hi = mid;
    else
      lo = mid + 1;
  }
  return NONE;
}

static void row_range(const KoDictionary *d, unsigned i, unsigned *lo, unsigned *hi) {
  Bytes group = d->groups + 6 * i;
  if (d->layout == SHARED) {
    Bytes offset = d->patterns + 4 * le16(group + 2);
    *lo = le32(offset);
    *hi = le32(offset + 4);
  } else {
    *lo = le32(group + 2);
    *hi = i + 1 == d->ng ? d->nr : le32(group + 8);
  }
}

#ifndef KO_LINEAR
#define KO_LINEAR 0
#endif
static unsigned prefix_lookup(const KoDictionary *d, unsigned first, Bytes key, unsigned n) {
  unsigned lo = le16(d->dir + 2 * first), hi = le16(d->dir + 2 * first + 2);
  unsigned second = 0;
  if (n) {
    second = syllable(key);
    if (second >= SYLLABLES) return NONE;
    ++second;
    key += 3;
    n -= 3;
  }
  while (lo < hi) {
    unsigned i = hi - lo <= KO_LINEAR ? lo : (lo + hi) / 2;
    Bytes group = d->groups + 6 * i;
    unsigned id = le16(group);
    if (second < id)
      hi = i;
    else if (second > id)
      lo = i + 1;
    else {
      row_range(d, i, &lo, &hi);
      unsigned stride = d->layout == SHARED ? 3 : 4;
      while (lo < hi) {
        unsigned j = hi - lo <= KO_LINEAR ? lo : (lo + hi) / 2;
        Bytes row = d->rows + stride * j;
        Bytes offset = d->suffixes + le16(row) * 2;
        unsigned start = le16(offset) * 3, end = le16(offset + 2) * 3;
        int delta = order(key, n, d->tails + start, end - start);
        if (delta < 0)
          hi = j;
        else if (delta > 0)
          lo = j + 1;
        else if (stride == 4)
          return le16(row + 2);
        else
          return le16(d->links + 2 * (le16(group + 4) + row[2]));
      }
      break;
    }
  }
  return NONE;
}

static void get_head(const KoDictionary *d, unsigned id, const char **text, size_t *length) {
  unsigned start = le32(d->heads + id * 4);
  *text = (const char *)d->text + start;
  *length = le32(d->heads + id * 4 + 4) - start;
}

static void compact_lookup(const KoDictionary *d, unsigned first, KoTerm *out) {
  if (out->length > 3 * d->width) return;
  Bytes key = (Bytes)out->surface + 3;
  unsigned n = (unsigned)out->length - 3;
  unsigned h =
      d->layout <= PACKED ? bucket_lookup(d, first, key, n) : prefix_lookup(d, first, key, n);
  if (h == NONE) return;
  get_head(d, h, &out->lemma, &out->lemma_len);
  unsigned alt = le16(d->aliases + h * 2);
  if (alt != NONE) get_head(d, alt, &out->pair, &out->pair_len);
}

/* Stream the exact KOA1 byte sequence in two passes. The first hashes
 * offsets and discovers the sorted key rank of each self-mapped head.
 * The second hashes the records. Only one key and the ranks are needed. */
typedef struct {
  uint32_t *rank;
  uint32_t hash, offset, seen, found, longest;
  int records;
} Canonical;

static uint32_t hash32(uint32_t h, uint32_t word) {
  h = (h ^ (word & 255)) * 16777619u;
  h = (h ^ ((word >> 8) & 255)) * 16777619u;
  h = (h ^ ((word >> 16) & 255)) * 16777619u;
  return (h ^ (word >> 24)) * 16777619u;
}

static int visit(const KoDictionary *d, Canonical *c, unsigned h, Bytes key, unsigned len) {
  if (!c->records) {
    if (h >= d->nh || c->seen >= d->count || len > 3 * d->width) return 0;
    if (len > c->longest) c->longest = len;
    if (h == c->found) {
      const char *text;
      size_t n;
      get_head(d, h, &text, &n);
      if (n == len && !memcmp(key, text, n)) c->rank[c->found++] = c->seen;
    }
    ++c->seen;
    c->hash = hash32(c->hash, c->offset);
    c->offset += 9 + len;
    return c->offset <= IMAGE_LIMIT - 4 * d->count;
  }
  unsigned alt = le16(d->aliases + h * 2);
  uint32_t hash = hash32(c->hash, c->rank[h]);
  hash = hash32(hash, alt == NONE ? UINT32_MAX : c->rank[alt]);
  hash = (hash ^ len) * 16777619u;
  for (unsigned i = 0; i < len; ++i)
    hash = (hash ^ key[i]) * 16777619u;
  c->hash = hash;
  return 1;
}

/* Merge the sorted runs for each length back into canonical key order. */
static int walk_buckets(const KoDictionary *d, Canonical *c, unsigned bytes) {
  unsigned unit = d->layout == RAW ? 3 : 2;
  unsigned group = 0, offset = 0;
  unsigned char key[KO_KEY_MAX];
  for (unsigned f = 0; f < SYLLABLES; ++f) {
    unsigned id = le16(d->dir + f * 2);
    if (id == NONE) continue;
    if (id != group++ || id >= d->ng) return 0;
    encode(key, f);
    Bytes bound = d->groups + 4 * id * (d->width + 1);
    if (le32(bound) != offset) return 0;
    Bytes row[MAX_WIDTH], end[MAX_WIDTH];
    unsigned runs[MAX_WIDTH], active = 0;
    for (unsigned i = 0; i < d->width; ++i) {
      unsigned next = le32(bound + (i + 1) * 4);
      if (next < offset || next > bytes || (next - offset) % (i * unit + 2)) return 0;
      if (next > offset) runs[active++] = i;
      row[i] = d->rows + offset;
      end[i] = d->rows + next;
      offset = next;
    }
    if (!active) return 0;
    while (active) {
      unsigned best = 0;
      for (unsigned k = 1; k < active; ++k) {
        unsigned a = runs[k], b = runs[best];
        if (order(row[a], a * unit, row[b], b * unit) < 0) best = k;
      }
      unsigned i = runs[best], len = unit * i;
      Bytes p = row[i];
      if (unit == 3) {
        if (!c->records && !valid(p, len)) return 0;
        memcpy(key + 3, p, len);
      } else {
        for (unsigned j = 0; j < i; ++j) {
          unsigned value = (p[2 * j] << 8) | p[2 * j + 1];
          if (value >= SYLLABLES) return 0;
          encode(key + 3 + j * 3, value);
        }
      }
      if (!visit(d, c, le16(p + len), key, 3 + 3 * i)) return 0;
      row[i] += len + 2;
      if (row[i] == end[i])
        runs[best] = runs[--active];
      else if (!c->records && memcmp(p, row[i], len) >= 0)
        return 0;
    }
  }
  return group == d->ng && offset == bytes;
}

static int walk_prefixes(const KoDictionary *d, Canonical *c) {
  unsigned char key[KO_KEY_MAX];
  if (le16(d->dir) || le16(d->dir + 2 * SYLLABLES) != d->ng) return 0;
  unsigned patterns = 0;
  unsigned shared = d->layout == SHARED, stride = shared ? 3 : 4;
  for (unsigned f = 0; f < SYLLABLES; ++f) {
    unsigned start = le16(d->dir + 2 * f), stop = le16(d->dir + 2 * f + 2);
    if (stop < start || stop > d->ng) return 0;
    if (start == stop) continue;
    encode(key, f);
    for (unsigned i = start; i < stop; ++i) {
      Bytes group = d->groups + 6 * i;
      unsigned second = le16(group);
      if (second > SYLLABLES || (i > start && second <= le16(group - 6))) return 0;
      unsigned prefix = second ? 6 : 3;
      if (second) encode(key + 3, second - 1);
      unsigned base = 0, slots = 0;
      if (shared) {
        /* First appearances are numbered in prefix order. No hidden rows. */
        unsigned pattern = le16(group + 2);
        if (pattern > patterns || pattern >= d->np) return 0;
        if (pattern == patterns) ++patterns;
        base = le16(group + 4);
        unsigned end = i + 1 == d->ng ? d->nl : le16(group + 10);
        if ((!i && base) || end > d->nl || base >= end || end - base > 256) return 0;
        slots = end - base;
      }
      unsigned lo, hi;
      row_range(d, i, &lo, &hi);
      if (lo >= hi || hi > d->nr || (!shared && !i && lo)) return 0;
      unsigned used = 0;
      for (unsigned j = lo; j < hi; ++j) {
        Bytes row = d->rows + stride * j;
        unsigned sid = le16(row);
        if (sid >= d->ns || (j > lo && sid <= le16(row - stride))) return 0;
        unsigned h;
        if (shared) {
          if (row[2] >= slots || row[2] > used) return 0;
          if (row[2] == used) ++used;
          h = le16(d->links + 2 * (base + row[2]));
        } else {
          h = le16(row + 2);
        }
        unsigned begin = 3 * le16(d->suffixes + sid * 2);
        unsigned len = 3 * le16(d->suffixes + sid * 2 + 2) - begin;
        if (len + prefix > KO_KEY_MAX || (!second && len)) return 0;
        memcpy(key + prefix, d->tails + begin, len);
        if (!visit(d, c, h, key, len + prefix)) return 0;
      }
      if (used != slots) return 0;
    }
  }
  return patterns == d->np;
}

static int check_pool(Bytes bounds, Bytes text, unsigned count, unsigned size, int short_offsets) {
  unsigned start = 0, prev = 0;
  if (short_offsets ? le16(bounds) : le32(bounds)) return 0;
  for (unsigned i = 0; i < count; ++i) {
    unsigned end = short_offsets ? 3 * le16(bounds + 2 * (i + 1)) : le32(bounds + 4 * (i + 1));
    if (end < start || end > size || (!short_offsets && start == end) ||
        !valid(text + start, end - start))
      return 0;
    if (i && order(text + prev, start - prev, text + start, end - start) >= 0) return 0;
    prev = start;
    start = end;
  }
  return start == size;
}

static int validate_compact(KoDictionary *d, unsigned size) {
  Bytes p = d->bytes;
  d->checksum = le32(p);
  d->layout = le32(p + 4);
  d->nh = le32(p + 8);
  unsigned text_size = le32(p + 12);
  d->width = le32(p + 16);
  d->ng = le32(p + 20);
  d->ns = le32(p + 24);
  unsigned tail_size = le32(p + 28);
  d->np = le32(p + 32);
  d->nl = le32(p + 36);
  d->nr = le32(p + 40);
  if (le32(p + 44) || d->layout < RAW || d->layout > SHARED || !d->nh || d->nh > NONE ||
      d->nh > d->count || !d->ng || d->ng > NONE || !d->width || d->width > MAX_WIDTH ||
      d->ns > NONE || d->np > NONE || d->nl > NONE || d->nr > d->count)
    return 0;

  unsigned left = size - 48;
  p += 48;
#define TAKE(field, bytes)                                                                         \
  do {                                                                                             \
    size_t n_ = (bytes);                                                                           \
    if (n_ > left) return 0;                                                                       \
    d->field = p;                                                                                  \
    p += n_;                                                                                       \
    left -= (unsigned)n_;                                                                          \
  } while (0)
  TAKE(aliases, 2 * d->nh);
  TAKE(heads, 4 * (d->nh + 1));
  TAKE(text, text_size);
  if (!check_pool(d->heads, d->text, d->nh, text_size, 0)) return 0;
  for (unsigned i = 0; i < d->nh; ++i) {
    unsigned h = le16(d->aliases + 2 * i);
    if (h != NONE && (h >= d->nh || h == i || le16(d->aliases + 2 * h) != i)) return 0;
  }
  if (d->layout <= PACKED) {
    if (d->ng > SYLLABLES || d->ns || tail_size || d->np || d->nl || d->nr) return 0;
    TAKE(dir, 2 * SYLLABLES);
    TAKE(groups, 4 * d->ng * (d->width + 1));
    d->rows = p;
  } else {
    int shared = d->layout == SHARED;
    if (!d->ns || !d->nr || (shared ? (!d->np || !d->nl) : (d->np || d->nl))) return 0;
    TAKE(dir, 2 * (SYLLABLES + 1));
    TAKE(groups, 6 * d->ng);
    TAKE(links, 2 * d->nl);
    if (shared) {
      TAKE(patterns, 4 * (d->np + 1));
      if (le32(d->patterns) || le32(d->patterns + 4 * d->np) != d->nr) return 0;
      for (unsigned i = 0; i < d->np; ++i) {
        if (le32(d->patterns + 4 * i) >= le32(d->patterns + 4 * i + 4)) return 0;
      }
    }
    TAKE(rows, (shared ? 3 : 4) * d->nr);
    TAKE(suffixes, 2 * (d->ns + 1));
    TAKE(tails, tail_size);
    if (left || !check_pool(d->suffixes, d->tails, d->ns, tail_size, 1)) return 0;
  }
#undef TAKE
  Canonical c = {.hash = 2166136261u, .rank = malloc(4 * d->nh)};
  if (!c.rank) return 0;
  int ok = 1;
  for (c.records = 0; c.records < 2 && ok; ++c.records) {
    ok = d->layout <= PACKED ? walk_buckets(d, &c, left) : walk_prefixes(d, &c);
    ok = ok && c.seen == d->count && c.found == d->nh && c.longest == 3 * d->width;
  }
  free(c.rank);
  return ok && c.hash == d->checksum;
}
