"""Only synthetic snapshots in a disposable private directory."""
from server import *
from loading import check
import struct

LANGS = """english arabic basque catalan chinese danish dutch finnish french german greek
hindi hungarian italian indonesian irish lithuanian nepali norwegian portuguese romanian
russian spanish swedish tamil turkish armenian serbian yiddish tagalog malay""".split()

def verify(c, names):
    for name in names:
        idx='i_'+name
        for _ in range(500):
            item=info(c,idx)
            if not int(item['indexing']) and int(item['num_docs'])==1:
                break
            time.sleep(.01)
        else:
            raise TimeoutError(idx)
        meta=item['index_definition']
        assert dict(zip(meta[::2],meta[1::2])).get('default_language','english')==name,meta
        q='공부' if name=='korean' else 'snowball'
        assert docs(c,idx,q)==['d:'+name+':1'],name
        assert count(c,idx,q)==1,name

def setup(c,names):
    for name in names:
        prefix='d:'+name+':'
        c.execute_command('FT.CREATE','i_'+name,'ON','HASH','PREFIX',1,prefix,
                          'LANGUAGE',name,'SCHEMA','body','TEXT')
        c.hset(prefix+'1','body','공부했다' if name=='korean' else 'snowball')
    verify(c,names)

assert len(LANGS)==31
with tempfile.TemporaryDirectory() as folder:
    with server('baseline',configured=False,workspace=folder) as c:
        setup(c,LANGS)
        assert c.save()
    with server(workspace=folder) as c:
        verify(c,LANGS)
        check(c,'lazy',False)
        setup(c,['korean'])
        assert c.save()
    with server(workspace=folder) as c:
        check(c,'lazy',True)
        verify(c,LANGS+['korean'])
        check(c,'lazy',True)
    print('31 original languages baseline -> direct, 32 direct -> direct passed')
    try:
        with server(configured=False,workspace=folder) as c:
            raise AssertionError('unexpected startup without analyzer')
    except RuntimeError as exc:
        assert 'incompatible Korean analyzer' in str(exc),str(exc)
        print('missing profile refused')

    # Generate a second structurally valid image by changing the last key.
    # Use a separately verified file in the disposable server directory.
    data=bytearray(Path(PROFILE['RS_KO_DICTIONARY']).read_bytes())
    last=ord(data[-3:].decode())
    assert last<0xd7a3
    data[-3:]=chr(last+1).encode()
    h=2166136261
    for b in data[16:]:
        h=((h^b)*16777619)&0xffffffff
    struct.pack_into('<I',data,12,h)
    other=Path(folder)/'other.bin'
    other.write_bytes(data)
    env={'RS_KO_DICTIONARY':str(other)}
    with server(extra=env) as c:
        setup(c,['korean'])
    try:
        with server(workspace=folder,extra=env) as c:
            raise AssertionError('unexpected startup with different dictionary')
    except RuntimeError as exc:
        assert 'incompatible Korean analyzer' in str(exc),str(exc)
        print('changed dictionary refused')
