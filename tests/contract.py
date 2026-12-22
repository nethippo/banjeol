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

class API(c.Structure):
    _fields_ = [('version',U),('size',S),('open',c.CFUNCTYPE(P,C)),('close',c.CFUNCTYPE(None,P)),
                ('fingerprint',c.CFUNCTYPE(U,P)),
                ('next',c.CFUNCTYPE(c.c_int,P,C,S,c.POINTER(S),c.c_int,c.POINTER(Term))),
                ('span',c.CFUNCTYPE(S,C,S)),
                ('stats',c.CFUNCTYPE(None,P,c.POINTER(S),c.POINTER(S)))]

lib=c.CDLL(str(Path(sys.argv[1]).resolve()))
lib.ko_get_api_v1.restype=c.POINTER(API)
api=lib.ko_get_api_v1().contents
assert api.version==1 and api.size==c.sizeof(API)
d=api.open(sys.argv[2].encode())
assert d and not api.open(b'/nonexistent/ko.bin')

entries, size = S(), S()
api.stats(d,c.byref(entries),c.byref(size))
image=Path(sys.argv[2]).read_bytes()
assert entries.value==int.from_bytes(image[4:8],'little') and size.value==len(image)
print('dictionary',entries.value,size.value)

def scan(s):
    data=s.encode()
    pos=S()
    out=Term()
    result=[]
    while True:
        code=api.next(d,data,len(data),c.byref(pos),0,c.byref(out))
        if not code:
            break
        assert code==1 and out.start<out.end==pos.value<=len(data)
        word=out.surface.decode()
        assert word==unicodedata.normalize('NFC',data[out.start:out.end].decode()).lower()
        assert api.span(data[out.start:],len(data)-out.start)==out.end-out.start
        lemma=c.string_at(out.lemma,out.lemma_len).decode() if out.lemma else word
        pair=c.string_at(out.pair,out.pair_len).decode() if out.pair else ''
        result.append((word,lemma,pair))
    return result

for path in sorted(Path('tests').glob('*-inputs.tsv')):
    failures=[]
    rows=list(csv.DictReader(path.open(),delimiter='\t'))
    for r in rows:
        w=r['word']
        a=scan(w)
        assert len(a)==1 and a==scan(unicodedata.normalize('NFD',w))
        _,lemma,pair=a[0]
        if r['target_family']:
            if lemma!=r['target_lemma'] or {pair,lemma}!={r['target_family'],r['target_family']+'하다'}:
                failures.append((w,lemma,pair))
        elif pair or (r['case']=='hold' and w!=lemma):
            failures.append((w,lemma,pair))
    print(path,len(rows),'failed',failures[:20])
    assert not failures
for w,expected in [('학교를','학교'),('학생이','학생'),('먹었다','먹다'),('아름다웠다','아름답다'),
                   ('읽었다','읽다'),('길이는','길이는'),('연구가','연구가'),('걸었다','걸었다'),
                   ('들었다','들었다'),('공부방','공부방'),('ABC123','abc123'),('Redis검색','redis검색')]:
    assert scan(w)[0][1]==expected, scan(w)
text='  학생이，한국어를\u00a0공부했습니다… Redis-8!  '
gold=scan(text)
assert [x[1] for x in gold]==['학생','한국어','공부하다','redis','8']
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    assert all(x==gold for x in pool.map(scan,[text]*2000))
for bad in [b'\xff',b'\x00',b'a\0b',b'\xc0\x80',b'\xed\xa0\x80',b'\xf4\x90\x80\x80',b'\xe0\x80',b'\xc2',b'x'*1025,b'x'*1048577]:
    assert api.next(d,bad,len(bad),c.byref(S()),0,c.byref(Term()))<0
with tempfile.TemporaryDirectory() as folder:
    file=Path(folder)/'bad.bin'
    good=Path(sys.argv[2]).read_bytes()
    for bad in (b'',good[:20],good[:-1],good+b'!',good[:8]+bytes(4)+good[12:],good[:200]+b'X'+good[201:]):
        file.write_bytes(bad)
        assert not api.open(bytes(file))
print('ABI, 2000 concurrent scans, NFC/NFD, raw spans, invalid UTF-8, corrupt dictionaries passed')
api.close(d)
