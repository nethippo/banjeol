"""Exercise the public ABI via a real dynamically loaded library."""
import concurrent.futures
import csv
import ctypes as c
from pathlib import Path
import sys
import tempfile
import unicodedata

P, S, U, C = c.c_void_p, c.c_size_t, c.c_uint32, c.c_char_p


class Term(c.Structure):
    _fields_ = [(x,S) for x in ('start','end','length','lemma_len','pair_len')]+[
        ('lemma',P),('pair',P),('surface',c.c_char*1025)]


Next = c.CFUNCTYPE(c.c_int, P, C, S, c.POINTER(S), c.c_int, c.POINTER(Term))


class API(c.Structure):
    _fields_ = [('version',U),('size',S),('open',c.CFUNCTYPE(P,C)),('close',c.CFUNCTYPE(None,P)),
                ('fingerprint',c.CFUNCTYPE(U,P)), ('next',Next),
                ('span',c.CFUNCTYPE(S,C,S)),
                ('stats',c.CFUNCTYPE(None,P,c.POINTER(S),c.POINTER(S)))]


class WithNormalize(API):
    _fields_ = [('normalize', Next)]


class WithResolve(WithNormalize):
    _fields_ = [('resolve', c.CFUNCTYPE(c.c_int, P, C, S, c.POINTER(Term)))]


class WithTokenizer(WithResolve):
    _fields_ = [('tokenizer_version', U)]


def load_api(path):
    lib = c.CDLL(str(Path(path).resolve()))
    lib.ko_get_api_v1.restype = c.POINTER(API)
    table = lib.ko_get_api_v1()
    api = table.contents
    assert api.version == 1 and api.size >= c.sizeof(API) and api.stats
    if api.size >= c.sizeof(WithTokenizer):
        api = c.cast(table, c.POINTER(WithTokenizer)).contents
    elif api.size >= c.sizeof(WithResolve):
        api = c.cast(table, c.POINTER(WithResolve)).contents
    elif api.size >= c.sizeof(WithNormalize):
        api = c.cast(table, c.POINTER(WithNormalize)).contents
    api.lib = lib
    return api


def fingerprint(image):
    # KOA2 retains the legacy profile ID separately from its own checksum.
    assert image[:4] in (b'KOA1', b'KOA2')
    offset = 16 if image[:4] == b'KOA2' else 12
    return int.from_bytes(image[offset:offset+4], 'little')


def check_stats(api, d, image):
    entries, size = S(), S()
    api.stats(d, c.byref(entries), c.byref(size))
    assert entries.value == int.from_bytes(image[4:8], 'little') and size.value == len(image)
    assert api.fingerprint(d) == fingerprint(image)
    print('dictionary', entries.value, size.value)


def exercise(api, d, image):
    check_stats(api, d, image)
    assert getattr(api, "tokenizer_version", None) == 2, "Banjeol tokenizer v2 required"
    normalize = getattr(api, 'normalize', None)

    def scan(s, joined=False):
        data = s.encode()
        pos, out = S(), Term()
        result = []
        while True:
            start = pos.value
            code = api.next(d, data, len(data), c.byref(pos), 0, c.byref(out))
            if normalize:
                # Reuse a populated output to catch stale borrowed pointers.
                p, plain = S(start), Term.from_buffer_copy(out)
                assert normalize(d, data, len(data), c.byref(p), 0, c.byref(plain)) == code
                assert p.value == pos.value
                assert not (plain.lemma or plain.pair or plain.lemma_len or plain.pair_len)
                assert (plain.start, plain.end, plain.length, plain.surface) == (
                    out.start, out.end, out.length, out.surface)
            if not code:
                break
            assert code == 1 and out.start < out.end == pos.value <= len(data)
            word = out.surface.decode()
            normalized = unicodedata.normalize('NFC', data[out.start:out.end].decode()).lower()
            if joined:
                normalized = normalized.replace('\u200c','').replace('\u200d','')
            assert word == normalized
            assert api.span(data[out.start:], len(data)-out.start) == out.end-out.start
            lemma = c.string_at(out.lemma, out.lemma_len).decode() if out.lemma else word
            pair = c.string_at(out.pair, out.pair_len).decode() if out.pair else ''
            result.append((word, lemma, pair))
        return result

    for path in sorted(Path(__file__).parent.glob('*-inputs.tsv')):
        failures = []
        with path.open(encoding='utf-8') as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
        for r in rows:
            w = r['word']
            a = scan(w)
            assert len(a) == 1 and a == scan(unicodedata.normalize('NFD', w))
            _, lemma, pair = a[0]
            if r['target_family']:
                if lemma != r['target_lemma'] or {pair,lemma} != {r['target_family'],r['target_family']+'하다'}:
                    failures.append((w,lemma,pair))
            elif pair or (r['case']=='hold' and w!=lemma):
                failures.append((w,lemma,pair))
        print(path.name, len(rows), 'failed', failures[:20])
        assert not failures
    for w,expected in [('학교를','학교'),('학생이','학생'),('먹었다','먹다'),('아름다웠다','아름답다'),
                       ('읽었다','읽다'),('길이는','길이는'),('연구가','연구가'),('걸었다','걸었다'),
                       ('들었다','들었다'),('공부방','공부방'),('ABC123','abc123'),('Redis검색','redis검색')]:
        assert scan(w)[0][1] == expected, scan(w)
    text = '  학생이，한국어를\u00a0공부했습니다… Redis-8!  '
    for delimiter in '·（）～〜，—…“':
        assert [x[0] for x in scan('서울'+delimiter+'부산')] == ['서울','부산']
        assert not scan(delimiter)
    assert scan('\ufeff공부했다') == scan('공부했다')
    for join in '\u200c\u200d':
        for form in ('NFC','NFD'):
            word = unicodedata.normalize(form, '공'+join+'부했다')
            assert scan(word, joined=True) == scan('공부했다')
        assert scan('a'+join+'b')[0][0] == 'a'+join+'b'
    assert scan('👨\u200d👩\u200d👧')[0][0] == '👨\u200d👩\u200d👧'
    for code in range(1,128):
        sep = not (chr(code).isalnum() or chr(code)=='_')
        assert len(scan('a'+chr(code)+'z')) == (2 if sep else 1)
    for fn in (api.next, api.normalize):
        for long_word in ['x'*1025, '가'*342, '가'*342, '🙂'*257, 'a'*1023+'환']:
            raw = ('  '+long_word+'·공부했다').encode()
            pos, term = S(), Term()
            assert fn(d, raw, len(raw), c.byref(pos), 0, c.byref(term)) == -2
            assert pos.value == 2 + len(long_word.encode()) and term.start == 2
            assert fn(d, raw, len(raw), c.byref(pos), 0, c.byref(term)) == 1
            assert term.surface.decode()=='공부했다'
        for raw in [b'x'*1025+b'\xff', b'x'*1025+b'\0']:
            assert fn(d, raw, len(raw), c.byref(S()), 0, c.byref(Term())) == -1
    gold = scan(text)
    assert [x[1] for x in gold] == ['학생','한국어','공부하다','redis','8']
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        assert all(x == gold for x in pool.map(scan, [text]*2000))
    for bad in [b'\xff',b'\x00',b'a\0b',b'\xc0\x80',b'\xed\xa0\x80',b'\xf4\x90\x80\x80',
                b'\xe0\x80',b'\xc2',b'x'*1025,b'x'*1048577]:
        for fn in ([api.next, normalize] if normalize else [api.next]):
            assert fn(d, bad, len(bad), c.byref(S()), 0, c.byref(Term())) < 0
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder)/'bad.bin'
        altered = bytearray(image)
        altered[-1] ^= 1
        for bad in (b'', image[:20], image[:-1], image+b'!', image[:8]+bytes(4)+image[12:], altered):
            file.write_bytes(bad)
            assert not api.open(bytes(file))
    print('ABI, 2000 concurrent scans, NFC/NFD, raw spans, invalid UTF-8, corrupt dictionaries passed')


if __name__ == '__main__':
    api = load_api(sys.argv[1])
    dictionary = api.open(bytes(Path(sys.argv[2])))
    assert dictionary and not api.open(b'/nonexistent/ko.bin')
    try:
        exercise(api, dictionary, Path(sys.argv[2]).read_bytes())
    finally:
        api.close(dictionary)
