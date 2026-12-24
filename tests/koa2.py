"""Compare dictionary layouts with a KOA1 oracle and the public C ABI.

python3 -B tests/koa2.py LIBRARY KOA1_FILE KOA2_FILE [KOA2_FILE ...]
Set KO_LEGACY_LIB to add a second, pre-upgrade library to the comparison.
"""
from contextlib import ExitStack
import ctypes as c
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unicodedata

from contract import S, Term, check_stats, fingerprint, load_api

ROOT = Path(__file__).resolve().parents[1]
FORMATS = {1: 'utf8', 2: 'u16', 3: 'suffix', 4: 'shared'}


def word32(data, at):
    return struct.unpack_from('<I', data, at)[0]


def legacy_mapping(image):
    """Decode expected UTF-8 byte strings independently of the C lookup code."""
    assert image[:4] == b'KOA1'
    count = word32(image, 4)
    rows = []
    for i in range(count):
        off = 16 + 4 * count + word32(image, 16 + 4 * i)
        lemma, pair, width = struct.unpack_from('<IIB', image, off)
        rows.append((image[off+9:off+9+width], lemma, pair))
    return {key: (rows[lemma][0], None if pair == 0xffffffff else rows[pair][0])
            for key, lemma, pair in rows}


def check_keys(api, dictionary, mapping):
    """Check every key in composed and decomposed spelling, plus near misses."""
    cursor, out = S(), Term()
    next_token = api.next
    resolve = getattr(api, "resolve", None)
    misses = 0
    borrowed = []
    for i, (key, expected) in enumerate(mapping.items()):
        decomposed = unicodedata.normalize('NFD', key.decode()).encode()
        # Flip only the low bit of the last Hangul syllable. This keeps the
        # same length and exercises nonmatches within occupied buckets.
        miss = key[:-1] + bytes([key[-1] ^ 1])
        if miss in mapping:
            miss = key + '힣'.encode()
            while miss in mapping:
                miss += '힣'.encode()
        for raw in (key, decomposed, miss):
            cursor.value = 0
            result = next_token(dictionary, raw, len(raw), c.byref(cursor), 0, c.byref(out))
            assert result == 1 and out.start == 0 and out.end == cursor.value == len(raw), raw
            if resolve and raw != decomposed:
                direct = Term()
                assert resolve(dictionary, raw, len(raw), c.byref(direct)) == 1
                assert direct.start == 0 and direct.end == len(raw)
                assert direct.surface == out.surface and direct.length == out.length
                assert direct.lemma == out.lemma and direct.pair == out.pair
                assert (direct.lemma_len, direct.pair_len) == (out.lemma_len, out.pair_len)
            if raw == miss:
                assert not (out.lemma or out.pair or out.lemma_len or out.pair_len), raw
                assert out.surface == miss and out.length == len(miss)
                misses += 1
                continue
            assert out.surface == key and out.length == len(key), raw
            lemma, pair = expected
            assert out.lemma and out.lemma_len == len(lemma)
            assert c.string_at(out.lemma, out.lemma_len) == lemma, raw
            if pair is None:
                assert not out.pair and not out.pair_len, raw
            else:
                assert out.pair and out.pair_len == len(pair)
                assert c.string_at(out.pair, out.pair_len) == pair, raw
            if i % 1024 == 0 or out.pair:
                borrowed.append((out.lemma, lemma))
                if pair:
                    borrowed.append((out.pair, pair))
    # A later lookup must never overwrite references returned by an earlier call.
    assert all(c.string_at(ptr, len(s)) == s for ptr, s in borrowed)
    print('NFC/NFD keys', len(mapping), 'unlisted', misses, flush=True)


def trace(fn, dictionary, raw, literal, normalized_only=False):
    pos, out = S(), Term()
    events = []
    while True:
        previous = pos.value
        result = fn(dictionary, raw, len(raw), c.byref(pos), literal, c.byref(out))
        if result <= 0:
            # v1 only reported KO_LIMIT. v2 also reports the recovery offset,
            # which is independently asserted in contract.py.
            events.append((result, pos.value if result != -2 else None))
            return events
        assert result == 1 and previous <= out.start < out.end == pos.value <= len(raw)
        if normalized_only:
            assert not (out.lemma or out.pair or out.lemma_len or out.pair_len)
        events.append((result, out.start, out.end, out.length, out.surface))


def check_edges(libraries):
    cases = [
        b'', b'\t\x7f', b'a\0b', b'abc\xf0\x90', b'abc\xed\xa0\x80',
        b'a'*1024, b'a'*1025, b'a'*(1024*1024+1),
        ' 힣가，공부했습니다! \u3000 각 각\n'.encode(),
        'USB123+계정.HELP@domain，개발했어요。한글🙂'.encode(),
        '각'.encode() * 341 + b'X', '가'.encode() * 342,
        '가'.encode() * 80, '가'.encode() * 81,
        '공부'.encode() + b'\xc0\x80', '가'.encode() + b'\xe1\x86',
        '가'.encode() + b'\xff',
        '각.공부，한국어를'.encode(),
        '첫ABC123_끝 Æ\u3000★ \u200b'.encode(),
    ]
    reference, old = libraries[0]
    for raw in cases:
        for literal in (0, 1):
            expected = trace(reference.next, old, raw, literal)
            for api, d in libraries:
                assert trace(api.next, d, raw, literal) == expected, raw[:128]
                fn = getattr(api, 'normalize', None)
                if fn:
                    assert trace(fn, d, raw, literal, True) == expected, raw[:128]
                assert api.span(raw, len(raw)) == reference.span(raw, len(raw))


def reseal(data):
    checksum = 2166136261
    for byte in memoryview(data)[16:]:
        checksum = ((checksum ^ byte) * 16777619) & 0xffffffff
    struct.pack_into('<I', data, 12, checksum)


def corruptions(api, image, out):
    """Structural checks must still run when the file checksum is valid."""
    def reject(data):
        out.write_bytes(data)
        assert not api.open(bytes(out)), data[:64].hex()

    for raw in (image[:63], image[:-1], image + b'\0'):
        reject(raw)
    def mutate(at, n, fmt='<I'):
        data = bytearray(image)
        struct.pack_into(fmt, data, at, n)
        assert data != image
        reseal(data)
        reject(data)

    for at, n in [(4, 0), (4, word32(image, 4) + 1), (8, 0xffffffff),
                  (16, fingerprint(image) ^ 1), (20, 0), (20, 5),
                  (24, 0), (24, 0xffffffff), (28, 0xffffffff),
                  (32, 81), (36, 0xffffffff)]:
        mutate(at, n)
    layout, heads, pool_size, width, groups = struct.unpack_from('<5I', image, 20)
    offsets = 64 + 2 * heads
    text = offsets + 4 * (heads + 1)
    index = text + pool_size
    mutate(64, heads, '<H')  # alias points beyond the last head
    mutate(offsets + 4, pool_size + 1)
    mutate(text, 0xff, 'B')  # invalid UTF-8 in a lemma
    if layout in (1, 2):
        bounds = index + 2 * 11172
        mutate(bounds, 1)
        first_record = bounds + 4 * groups * (width + 1)
        tail_length = next(i for i in range(width) if word32(image, bounds + 4 * (i+1)))
        mutate(first_record + tail_length * (3 if layout == 1 else 2), heads, '<H')
    else:
        prefixes = index + 2 * (11172 + 1)
        mutate(index, 1, '<H')
        mutate(prefixes, 0xffff, '<H')
        if layout == 3:
            mutate(prefixes + 2, 0xffffffff)
            mutate(prefixes + 6 * groups, 0xffff, '<H')  # unknown suffix
        else:
            mutate(prefixes + 2, 0xffff, '<H')  # unknown pattern
            bindings = prefixes + 6 * groups
            mutate(bindings, heads, '<H')  # unknown binding
            patterns, links, rows = struct.unpack_from('<III', image, 48)
            bounds = bindings + 2 * links
            first = bounds + 4 * (patterns + 1)
            mutate(first + 2, 255, 'B')  # invalid local head slot
            mutate(first, 65535, '<H')
            mutate(first + 3 * rows, 1, '<H')  # suffix pool must start at zero
            # An unused pattern cannot hide malformed rows outside the traversal.
            altered = bytearray(image)
            altered[first + 3 * rows:first + 3 * rows] = b'\xff\xff\x00'
            altered[first:first] = struct.pack('<I', rows + 1)
            struct.pack_into('<I', altered, 8, len(altered) - 16)
            struct.pack_into('<I', altered, 48, patterns + 1)
            struct.pack_into('<I', altered, 56, rows + 1)
            reseal(altered)
            reject(altered)


def check_compiler(api, layout, directory):
    """Exercise ordering, a changed mapping and a stale logical ID."""
    def compile_image(lines, seed):
        source = directory/'fixture.tsv'
        source.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        path = directory/'fixture.bin'
        subprocess.run([sys.executable, '-B', str(ROOT/'tools/compile_dict.py'), str(path),
                        '--format', FORMATS[layout], '--source', str(source),
                        '--guards', str(ROOT/'data/seed-guards.txt')],
                       env=dict(os.environ, PYTHONHASHSEED=str(seed)),
                       check=True, stdout=subprocess.DEVNULL)
        data = path.read_bytes()
        assert data[:4] == b'KOA2' and word32(data, 20) == layout
        d = api.open(bytes(path))
        assert d
        api.close(d)
        return data

    lines = (ROOT/'data/seed.tsv').read_text(encoding='utf-8').splitlines()
    image = compile_image(lines, 1)
    assert image == compile_image(reversed(lines), 2)
    corruptions(api, image, directory/'bad.bin')

    # Both files pass open() before mutation. Retain an obsolete profile ID
    # after replacing a single adverb with another one of the same length.
    left = compile_image(lines + ['힣힢\t부사'], 3)
    right = bytearray(compile_image(lines + ['힣힣\t부사'], 4))
    assert word32(left, 4) == word32(right, 4)
    assert fingerprint(left) != fingerprint(right)
    right[16:20] = left[16:20]
    reseal(right)
    stale = directory/'stale.bin'
    stale.write_bytes(right)
    assert not api.open(bytes(stale)), 'accepted stale RDB profile ID'


def main(lib, reference, *candidates):
    api = load_api(lib)
    assert getattr(api, 'normalize', None), 'expected optional normalize callback'
    old = reference.read_bytes()
    mapping = legacy_mapping(old)
    assert len(mapping) == word32(old, 4)
    with tempfile.TemporaryDirectory() as folder, ExitStack() as cleanup:
        libraries = []

        def exercise(runtime, path, image):
            d = runtime.open(bytes(path))
            assert d, path
            cleanup.callback(runtime.close, d)
            libraries.append((runtime, d))
            check_stats(runtime, d, image)
            check_keys(runtime, d, mapping)

        if os.getenv('KO_LEGACY_LIB'):
            exercise(load_api(os.environ['KO_LEGACY_LIB']), reference, old)
        exercise(api, reference, old)
        for path in candidates:
            image = path.read_bytes()
            layout = word32(image, 20)
            assert image[:4] == b'KOA2' and layout in FORMATS
            assert fingerprint(image) == fingerprint(old)
            assert word32(image, 4) == len(mapping)
            check_compiler(api, layout, Path(folder))
            exercise(api, path, image)
        check_edges(libraries)
    print('KOA2 comparison passed', len(candidates), 'candidate(s)')


if __name__ == '__main__':
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    main(sys.argv[1], *map(Path, sys.argv[2:]))
