"""KOA2 writer. The canonical mapping is determined by compile_dict.py."""
from collections import defaultdict
from itertools import groupby
from struct import pack, unpack_from

FORMATS = ('koa1', 'utf8', 'u16', 'suffix', 'shared')
SYLLABLES = 11172
ABSENT = 0xffff


def syllable(c):
    return ord(c) - 0xac00


def words16(values):
    return pack(f'<{len(values)}H', *values)


def words32(values):
    return pack(f'<{len(values)}I', *values)


def checksum(data):
    h = 2166136261
    for b in data:
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h


def pool(words, short=False):
    """Suffix offsets count syllables. Head offsets count UTF-8 bytes."""
    text = bytearray()
    bounds = [0]
    for word in words:
        text.extend(word.encode())
        bounds.append(len(text) // 3 if short else len(text))
    if short and bounds[-1] > ABSENT:
        raise ValueError('suffix pool exceeds 16-bit offsets, use u16 or koa1')
    return (words16 if short else words32)(bounds) + text, len(text)


def buckets(mapping, layout):
    groups = defaultdict(lambda: defaultdict(list))
    width = max(map(len, mapping))
    for w in sorted(mapping):
        groups[w[0]][len(w)].append(w)
    first = [ABSENT] * SYLLABLES
    bounds, records = [], bytearray()
    for i, (ch, lengths) in enumerate(groups.items()):
        first[syllable(ch)] = i
        for length in range(1, width + 1):
            bounds.append(len(records))
            for w in lengths[length]:
                tail = w[1:]
                if layout == 'utf8':
                    records.extend(tail.encode())
                else:
                    # Big endian inside keys keeps memcmp in syllable order.
                    records.extend(pack(f'>{length-1}H', *map(syllable, tail)))
                records.extend(pack('<H', mapping[w]))
        bounds.append(len(records))
    return (len(groups), 0, 0, 0, 0, 0), words16(first) + words32(bounds) + records


def patterns(mapping, shared):
    """Only exact lists share storage. Local head slots are bound by each prefix."""
    suffixes = sorted({w[2:] for w in mapping})
    if len(suffixes) > ABSENT:
        raise ValueError('too many suffixes, use u16 or koa1')
    ids = {s: i for i, s in enumerate(suffixes)}
    strings, nbytes = pool(suffixes, short=True)
    first = [0] * (SYLLABLES + 1)
    prefixes, links, rows = bytearray(), [], bytearray()
    offsets = [0]
    seen = {}
    for prefix, words in groupby(sorted(mapping), key=lambda w: w[:2]):
        first[syllable(prefix[0]) + 1] += 1
        second = 0 if len(prefix) == 1 else syllable(prefix[1]) + 1
        if shared:
            slots = {}
            pattern = tuple((ids[w[2:]], slots.setdefault(mapping[w], len(slots))) for w in words)
            if len(slots) > 256:
                raise ValueError('more than 256 heads per prefix, use suffix or koa1')
            if pattern not in seen:
                seen[pattern] = len(seen)
                for sid, slot in pattern:
                    rows.extend(pack('<HB', sid, slot))
                offsets.append(len(rows) // 3)
            if max(seen[pattern], len(links)) >= ABSENT:
                raise ValueError('too many shared groups or bindings, use suffix or koa1')
            prefixes.extend(pack('<HHH', second, seen[pattern], len(links)))
            links.extend(slots)
        else:
            prefixes.extend(pack('<HI', second, len(rows) // 4))
            for w in words:
                rows.extend(pack('<HH', ids[w[2:]], mapping[w]))
    for i in range(SYLLABLES):
        first[i+1] += first[i]
    if first[-1] > ABSENT or len(links) > ABSENT:
        raise ValueError('too many prefixes or bindings, use u16 or koa1')
    counts = (first[-1], len(suffixes), nbytes, len(seen), len(links),
              len(rows) // (3 if shared else 4))
    index = words16(first) + prefixes + words16(links)
    if shared:
        index += words32(offsets)
    return counts, index + rows + strings


def compact(layout, mapping, heads, pairs, logical):
    head_ids = {h: i for i, h in enumerate(sorted(heads))}
    if len(heads) > ABSENT:
        raise ValueError('more than 65535 heads, use koa1')
    text, nbytes = pool(head_ids)
    aliases = words16([head_ids.get(pairs.get(h), ABSENT) for h in head_ids])
    indexed = {k: head_ids[v] for k, v in mapping.items()}
    if layout in ('utf8', 'u16'):
        counts, index = buckets(indexed, layout)
    else:
        counts, index = patterns(indexed, layout == 'shared')
    fields = (logical, FORMATS.index(layout), len(heads), nbytes, max(map(len, mapping)),
              *counts, 0)
    body = words32(fields) + aliases + text + index
    if len(body) > 256 * 1024 * 1024:
        raise ValueError('oversized dictionary')
    return pack('<4sIII', b'KOA2', len(mapping), len(body), checksum(body)) + body


def read_shared(image):
    """Recover the logical mapping from a pinned shared KOA2 for layout builds."""
    magic, count, size, _ = unpack_from('<4sIII', image)
    if magic != b'KOA2' or size != len(image) - 16:
        raise ValueError('Invalid KOA2 release image')
    _, layout, nh, text_size, _, ng, ns, tail_size, np, nl, nr, _ = unpack_from('<12I', image, 16)
    if layout != FORMATS.index('shared'):
        raise ValueError('Expected shared KOA2')
    pos = 64

    def take(fmt, n):
        nonlocal pos
        result = unpack_from(f'<{n}{fmt}', image, pos)
        pos += n * (2 if fmt == 'H' else 4)
        return result

    def strings(offsets, length, unit):
        nonlocal pos
        start = pos
        pos += length
        return [image[start + a*unit:start + b*unit].decode('utf-8')
                for a, b in zip(offsets, offsets[1:])]

    aliases = take('H', nh)
    heads = strings(take('I', nh + 1), text_size, 1)
    pairs = {heads[i]: heads[j] for i, j in enumerate(aliases) if j != ABSENT}
    directory = take('H', SYLLABLES + 1)
    groups = [take('H', 3) for _ in range(ng)]
    links = take('H', nl)
    bounds = take('I', np + 1)
    rows = pos
    pos += nr * 3
    tails = strings(take('H', ns + 1), tail_size, 3)
    mapping = {}
    for first, (low, high) in enumerate(zip(directory, directory[1:])):
        for second, pattern, binding in groups[low:high]:
            prefix = chr(0xac00 + first) + (chr(0xac00 + second - 1) if second else '')
            for j in range(bounds[pattern], bounds[pattern + 1]):
                tail, slot = unpack_from('<HB', image, rows + 3 * j)
                mapping[prefix + tails[tail]] = heads[links[binding + slot]]
    if pos != len(image) or len(mapping) != count:
        raise ValueError('Incomplete shared KOA2 mapping')
    return mapping, set(heads), pairs
