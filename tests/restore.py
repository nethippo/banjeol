"""Only synthetic snapshots in a disposable private directory."""
from server import *
from contract import fingerprint
from loading import IMAGE, check
import struct
import sys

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

def legacy_image(folder):
    """Use the code-independent KOA1 layout to build the changed-profile fixture."""
    if IMAGE[:4] == b'KOA1':
        return Path(PROFILE['RS_KO_DICTIONARY'])
    override = os.getenv('KO_LEGACY_DICT')
    if override:
        old = Path(override).resolve()
        previous = old.read_bytes()
        assert previous[:4] == b'KOA1' and fingerprint(previous) == fingerprint(IMAGE)
        return old
    old = Path(folder)/'legacy.bin'
    for lexicon, guards in [('seed.tsv', 'seed-guards.txt'), ('lexicon.tsv', 'guards.txt')]:
        source, exclusions = ROOT/'data'/lexicon, ROOT/'data'/guards
        if source.is_file() and exclusions.is_file():
            subprocess.run([sys.executable, '-B', str(ROOT/'tools/compile_dict.py'), str(old),
                            '--format', 'koa1', '--source', str(source), '--guards', str(exclusions)],
                           check=True)
            if fingerprint(old.read_bytes()) == fingerprint(IMAGE):
                return old
    raise AssertionError('Set KO_LEGACY_DICT to the corresponding KOA1 file')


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

    old = legacy_image(folder)
    if IMAGE[:4] == b'KOA2':
        legacy = {'RS_KO_DICTIONARY': str(old)}
        if 'KO_LEGACY_LIB' in os.environ:
            legacy['RS_KO_LIBRARY'] = str(Path(os.environ['KO_LEGACY_LIB']).resolve())
        # With both overrides, run a real downlevel module on the same snapshot.
        module = 'direct'
        if 'KO_LEGACY_MODULE' in os.environ:
            path = Path(os.environ['KO_LEGACY_MODULE']).resolve()
            assert path.suffix == '.so'
            module = str(path.with_suffix(''))
        with server(module, workspace=folder, extra=legacy) as c:
            verify(c, LANGS + ['korean'])
            state = c.info('search_ko')
            assert state['search_ko_dictionary_bytes'] == old.stat().st_size
            assert state['search_ko_dictionary_fingerprint'] == fingerprint(IMAGE)
            assert c.save()
        with server(workspace=folder) as c:
            check(c, 'lazy', True)
            verify(c, LANGS + ['korean'])
        print('KOA2 -> KOA1 -> KOA2 snapshots passed')

    # Generate a second structurally valid image by changing the last key.
    # Use a separately verified file in the disposable server directory.
    data=bytearray(old.read_bytes())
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
