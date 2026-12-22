"""Python application comparator. Preserve the raw field, index a second field."""
import ctypes as c
from server import PROFILE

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

lib=c.CDLL(PROFILE['RS_KO_LIBRARY'])
lib.ko_get_api_v1.restype=c.POINTER(API)
api=lib.ko_get_api_v1().contents
assert api.version==1 and api.size==c.sizeof(API)
d=api.open(PROFILE['RS_KO_DICTIONARY'].encode())
assert d

def canonical(s):
    data=s.encode()
    pos=S()
    out=Term()
    result=[]
    while True:
        code=api.next(d,data,len(data),c.byref(pos),0,c.byref(out))
        if not code:
            break
        assert code==1
        head=c.string_at(out.lemma,out.lemma_len) if out.lemma else out.surface
        if out.pair and out.pair_len<len(head):
            head=c.string_at(out.pair,out.pair_len)
        result.append(head)
    return b' '.join(result).decode()
