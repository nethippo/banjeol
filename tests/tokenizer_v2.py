"""Regression checks for tokenizer v2. Only disposable Redis Unix sockets are used."""
import os
from pathlib import Path
import tempfile
import time
import unicodedata as ud

from server import count, docs, expect_error, info, server


def create(c, name, prefix, *args, scan=False):
    options = [] if scan else ['SKIPINITIALSCAN']
    assert c.execute_command('FT.CREATE', name, 'ON', 'HASH', 'PREFIX', 1, prefix,
                             'LANGUAGE', 'ko', *options, *args, 'SCHEMA',
                             'body', 'TEXT', 'other', 'TEXT', 'tag', 'TAG',
                             'amount', 'NUMERIC') == 'OK'


def both(c, idx, q, keys, *opts):
    got = docs(c, idx, q, *opts)
    assert got == sorted(keys), (idx, q, opts, got, keys)
    assert count(c, idx, q, *opts) == len(keys), (idx, q, opts)


def put(c, key, text, other=''):
    c.hset(key, mapping={'body': text, 'other': other, 'tag': 'green', 'amount': 7})


def wait_index(c, idx, n):
    for _ in range(500):
        meta = info(c, idx)
        if not int(meta['indexing']) and int(meta['num_docs']) == n:
            assert int(meta['hash_indexing_failures']) == 0
            return
        time.sleep(.01)
    raise AssertionError((idx, meta))


def separators(c):
    create(c, 'texts', 't:', 'STOPWORDS', 0)
    put(c, 't:1', '서울 — 부산')
    put(c, 't:2', '공부 … 시작')
    put(c, 't:3', '서울')
    put(c, 't:4', '서울 대전 부산')
    for q in ('서울 — 부산', '서울 부산', '서울—부산', '— 서울 부산 —',
              '서울 “ 부산', '@body:(서울 … 부산)', '서울 부산 -—', '서울 부산 ~—'):
        both(c, 'texts', q, ['t:1', 't:4'])
    both(c, 'texts', '공부 … 시작', ['t:2'])
    both(c, 'texts', '서울 — 부산', ['t:1','t:4'], 'VERBATIM')
    both(c, 'texts', '서울 $p 부산', ['t:1','t:4'], 'PARAMS', 2, 'p', '—')
    both(c, 'texts', '"서울 — 부산"', ['t:1'])
    both(c, 'texts', '서울 | —', ['t:1','t:3','t:4'])
    both(c, 'texts', '(— | 공부) 시작', ['t:2'])
    both(c, 'texts', '서울 -(— | 대전)', ['t:1','t:3'])
    for q in ('—', '— …', '— | …', '-—', '~—', '-(— | …)', '"—"', '@body:(—)'):
        both(c, 'texts', q, [])
    for dialect in (None, 1, 2, 3, 4):
        opts = [] if dialect is None else ['DIALECT', dialect]
        for cmd in ('FT.SEARCH', 'FT.AGGREGATE'):
            raw = c.execute_command(cmd,'texts','서울 — 부산',*opts)
            control = c.execute_command(cmd,'texts','서울 부산',*opts)
            # Results with equal scores may be in a different order.
            if cmd == 'FT.SEARCH':
                assert sorted(raw[1::2]) == sorted(control[1::2]) == ['t:1','t:4']
            else:
                assert raw[0] == control[0] and len(raw) == len(control)
            assert len(raw) == (5 if cmd == 'FT.SEARCH' else 3), (cmd, dialect, raw)
    for q in ('x'*1025, '서울 — '+'x'*1025, '—'.join(['서울']*65)):
        for cmd in ('FT.SEARCH','FT.AGGREGATE'):
            expect_error(c, cmd, 'texts', q, 'DIALECT', 2)
    # Confirm that surviving OR branches retain their field mask.
    put(c, 't:5', '대전', '서울')
    both(c, 'texts', '@body:(서울 | —)', ['t:1','t:3','t:4'])
    both(c, 'texts', '@other:(— | 서울)', ['t:5'])
    print('Standalone separators, AND/OR/NOT, optional, quotes, fields, parameters and dialects passed')


def punctuation(c):
    create(c, 'punc', 'p:', 'STOPWORDS', 1, '무시')
    for i, sep in enumerate('·（）～〜，'):
        put(c, 'p:'+str(i), '서울'+sep+'부산')
    expected = ['p:'+str(i) for i in range(6)]
    for q in ('서울 부산','서울·부산','서울（부산）','서울～부산','서울〜부산','서울，부산'):
        both(c, 'punc', q, expected)
    put(c,'p:g','공부（학습）했다')
    both(c, 'punc','공부 학습',['p:g'])
    for i, text in enumerate(('\ufeff공부했다','공\u200c부했다','공\u200d부했다',
                              ud.normalize('NFD','공\u200d부했다'),'공부했다')):
        put(c,'p:j'+str(i),text)
    joined = ['p:j'+str(i) for i in range(5)]
    for q in ('공부하다','공\u200c부했다','\ufeff공부했다'):
        both(c,'punc',q,joined+['p:g'])
    hits = c.execute_command('FT.SEARCH','punc','공부하다','RETURN',1,'body','HIGHLIGHT',
                             'FIELDS',1,'body','DIALECT',2)
    text = dict(zip(hits[1::2],hits[2::2]))
    assert '<b>공\u200d부했다</b>' in text['p:j2'][1], text
    assert '\ufeff<b>공부했다</b>' in text['p:j0'][1], text
    print('Unicode punctuation, BOM, joiners, normalization and original highlight spans passed')


def limits(c):
    create(c, 'bounds','b:', 'STOPWORDS', 1,'무시')
    cases = [('word '+'x'*1024,'',1),('word '+'x'*1025,'',1),
             ('word '+'가'*342+'·공부했다','',1),
             ('word'+' '*(1048576-4),'',1),('word'+' '*(1048577-4),'',0),
             ('a '*32768,'b '*32768,1),('a '*32768,'b '*32769,0),
             (b'word x\0end','',0),(b'word x\xff','',0),(b'x'*1025+b'\xff','',0),
             ('word '+'무시 '*65537,'',1),('word'+' '*600000,'other'+' '*600000,1),
             ('x'*1025,'',1)]
    keys = []
    for i, (a,b,valid) in enumerate(cases):
        key='b:'+str(i)
        put(c,key,a,b)
        assert c.exists(key)
        if valid:
            keys.append(key)
        for q in ('*','@tag:{green}','@amount:[7 7]'):
            both(c,'bounds',q,keys)
    both(c,'bounds','공부하다',['b:2'])
    put(c,'b:1','서울 '+'x'*1025+' 부산')
    both(c,'bounds','서울 부산',['b:1'])
    both(c,'bounds','"서울 부산"',[])
    put(c,'b:1','서울 부산')
    both(c,'bounds','"서울 부산"',['b:1'])
    put(c,'b:1',b'word\0')
    both(c,'bounds','서울 부산',[])
    put(c,'b:1','서울 부산')
    both(c,'bounds','서울 부산',['b:1'])
    meta=info(c,'bounds')
    stats=c.info('search_ko')
    assert int(meta['hash_indexing_failures']) == 6,meta
    assert stats['search_ko_invalid_inputs']==4,stats
    assert stats['search_ko_limit_errors']==2,stats
    assert stats['search_ko_skipped_tokens']==4,stats
    print('Long tokens, preservation of HASH/TAG/NUMERIC, limits, invalid data and updates passed', stats)


def private_terms(c):
    create(c,'visible','v:')
    put(c,'v:1','공부했다')
    for q in ('공부','공부하다','공부했다','공부*'):
        both(c,'visible',q,['v:1'])
    for q in ('*공부하다*',"w'*공부하다*'",'공부하다*','*공부하다'):
        both(c,'visible',q,[])
    for dist in (1,2,3):
        result = c.execute_command('FT.SPELLCHECK','visible','공부하다','DISTANCE',dist,'DIALECT',2)
        assert '공부했다' in str(result) and '\\x1e' not in repr(result),result
    for cmd in [('FT.EXPLAIN','visible','공부하다'),
                ('FT.PROFILE','visible','SEARCH','QUERY','공부하다')]:
        result=c.execute_command(*cmd,'DIALECT',2)
        assert '\\x1e' not in repr(result),result
    c.execute_command('FT.CREATE','suffix','PREFIX',1,'s:','LANGUAGE','ko','SKIPINITIALSCAN',
                      'SCHEMA','body','TEXT','WITHSUFFIXTRIE')
    put(c,'s:1','공부했다')
    for q in ('*공부하다*', "w'*공부하다*'"):
        both(c,'suffix',q,[])
    both(c,'suffix','공부하다',['s:1'])
    # The stored spelling is more than two edits away. Its internal key
    # would match the edit radius exactly if fuzzy expansion exposed stems.
    put(c,'s:2','공부했습니다')
    both(c,'suffix','공부하다',['s:1','s:2'])
    both(c,'suffix','%%공부하다%%',['s:1'])
    print('Prefix, infix, wildcard, fuzzy, spellcheck, explain and profile outputs passed')


def migration():
    old_module=os.getenv('KO_V1_MODULE')
    old_lib=os.getenv('KO_V1_LIB')
    if not (old_module and old_lib):
        print('Set KO_V1_MODULE and KO_V1_LIB to exercise v1 migration')
        return
    env={'RS_KO_LIBRARY':old_lib}
    with tempfile.TemporaryDirectory() as work:
        with server(module=str(Path(old_module).with_suffix('')), extra=env, workspace=work) as c:
            create(c,'old','doc:')
            put(c,'doc:1','서울·부산')
            put(c,'doc:2','공\u200d부했다')
            both(c,'old','서울 부산',[])
            assert c.save()
        try:
            with server(workspace=work):
                raise AssertionError('accepted a v1 index')
        except RuntimeError as exc:
            assert 'incompatible Korean tokenizer version' in str(exc),exc
        # On this disposable copy, export only HASH data and create a fresh v2 index.
        with server(module=str(Path(old_module).with_suffix('')), extra=env, workspace=work) as c:
            rows = {key:c.hgetall(key) for key in ('doc:1','doc:2')}
        with server(extra=env) as c:
            expect_error(c,'FT.CREATE','v2','LANGUAGE','ko','SCHEMA','body','TEXT')
        with server() as c:
            for key,row in rows.items():
                c.hset(key,mapping=row)
            create(c,'next','doc:',scan=True)
            wait_index(c,'next',len(rows))
            both(c,'next','서울 부산',['doc:1'])
            both(c,'next','공부하다',['doc:2'])
            create(c,'replacement','doc:',scan=True)
            wait_index(c,'replacement',len(rows))
            c.execute_command('FT.ALIASADD','live','next')
            c.execute_command('FT.ALIASUPDATE','live','replacement')
            both(c,'live','서울 부산',['doc:1'])
            c.execute_command('FT.ALIASUPDATE','live','next')
            both(c,'live','공부하다',['doc:2'])
        print('v1 library and RDB refusal, HASH reindex, alias switch and rollback passed')


if __name__=='__main__':
    with server() as c:
        separators(c)
        punctuation(c)
        limits(c)
        private_terms(c)
    migration()
