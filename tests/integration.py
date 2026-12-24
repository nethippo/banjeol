"""End-to-end comparison. Only disposable, private sockets are opened."""
import csv
from collections import defaultdict
import json
import unicodedata as ud
from server import *
import platform

def create(c,idx,prefix,lang='ko'):
    # These prefixes are empty. Existing HASH scans are tested in loading.py and tokenizer_v2.py.
    assert c.execute_command('FT.CREATE',idx,'ON','HASH','PREFIX',1,prefix,'LANGUAGE',lang,
                             'STOPWORDS',0,'SKIPINITIALSCAN','SCHEMA','body','TEXT','raw','TEXT',
                             'NOSTEM','category','TAG','amount','NUMERIC')=='OK'

def both(c,idx,q,keys,*opts):
    found=docs(c,idx,q,*opts)
    assert found==sorted(keys),(idx,q,opts,found,keys)
    n=count(c,idx,q,*opts)
    assert n==len(keys),(idx,q,opts,n,keys)

def invalid():
    for cflag,eflag in [(False,False),(False,True),(True,False)]:
        with server(configured=cflag,enabled=eflag) as c:
            for tag in ('ko','KOREAN'):
                expect_error(c,'FT.CREATE','bad','LANGUAGE',tag,'SCHEMA','body','TEXT')
            create(c,'en','en:','english')
            c.hset('en:1','body','flying')
            both(c,'en','fly',['en:1'])
            expect_error(c,'FT.SEARCH','en','study','LANGUAGE','ko')
    for extra in ({'RS_KO_LIBRARY':'missing'}, {'RS_KO_LIBRARY':'/missing.so'},
                  {'RS_KO_DICTIONARY':'/missing.bin'}, {'RS_KO_DICTIONARY':str(ROOT/'data/rules.txt')},
                  {'RS_KO_LIBRARY':f'/lib/{platform.machine()}-linux-gnu/libc.so.6'}):
        try:
            with server(extra=extra,config={'load-mode':'eager'}):
                raise AssertionError(extra)
        except RuntimeError as ex:
            assert 'Invalid Banjeol' in str(ex),str(ex)[-380:]
    print('Startup flags, missing library, invalid dictionary and ABI entry point passed',flush=True)

def commands(c):
    create(c,'ko','doc:','Ko')
    cmd=c.execute_command
    definition=info(c,'ko')['index_definition']
    assert dict(zip(definition[::2],definition[1::2]))['default_language']=='korean'
    expect_error(c,'FT.CREATE','bad','LANGUAGE','ko','LANGUAGE_FIELD','lang','SCHEMA','x','TEXT')
    expect_error(c,'FT.CREATE','bad','NOFIELDS','LANGUAGE','ko','SCHEMA','x','TEXT')
    expect_error(c,'FT.SEARCH','ko','공부','LANGUAGE','english')
    expect_error(c,'FT.SEARCH','ko','공부','EXPANDER','SBSTEM')
    expect_error(c,'FT.AGGREGATE','ko','공부','LANGUAGE','english')
    create(c,'en','en:','english')
    expect_error(c,'FT.SEARCH','en','공부','LANGUAGE','KO')
    def write(k,body,raw='',tag='학습'):
        c.hset('doc:'+k,mapping={'body':body,'raw':raw,'category':tag,'amount':int(k)})
    write('1','학생이 한국어를 공부했다','공부했다')
    write('2','공부','공부')
    write('3','공부방','공부하다','장소')
    write('4','한국어 공부했습니다，사과를 먹었다')
    write('5','다른 글','공부했다','공부하다')
    write('6','공부 공부하다 공부했다')
    target=['doc:1','doc:2','doc:4','doc:6']
    for q in ('공부','공부했다','공부했습니다','공부를','공부하다','공부한',ud.normalize('NFD','공부했다')):
        both(c,'ko','@body:'+q,target,'LANGUAGE','KOREAN')
    both(c,'ko','@body:공부',target)
    both(c,'ko','@raw:공부',['doc:2'])
    both(c,'ko','공부',target)
    both(c,'ko','@body|raw:공부',target)
    both(c,'ko','@body|raw:공부하다',target+['doc:3'])
    both(c,'ko','공부했다',target+['doc:5'])
    both(c,'ko','@raw:공부하다',['doc:3'])
    both(c,'ko','@raw:공부한',[])
    both(c,'ko','@body:공부',['doc:2','doc:6'],'VERBATIM')
    both(c,'ko','@body:"공부"',['doc:2','doc:6'])
    both(c,'ko','@body:공부*',target+['doc:3'])
    both(c,'ko','@category:{공부}',[])
    both(c,'ko','@category:{공부하다}',['doc:5'])
    both(c,'ko','@body:(학생 한국어 공부)',['doc:1'])
    both(c,'ko','@body:(학생，한국어)',['doc:1'])
    both(c,'ko','@body:(한국어 $q)',['doc:1','doc:4'],'PARAMS',2,'q','공부')
    both(c,'ko','@body:(한국어 공부)',['doc:1','doc:4'],'SLOP',0,'INORDER')
    both(c,'ko','@body:공부 @amount:[1 2]',['doc:1','doc:2'])
    both(c,'ko','@body:공부 -@body:한국어',['doc:2','doc:6'])
    both(c,'ko','@body:사과|@body:학생',['doc:1','doc:4'])
    both(c,'ko','@body:공부',['doc:1','doc:4'],'INKEYS',2,'doc:1','doc:4')
    both(c,'ko','@body:"학생이 한국어를"',['doc:1'])
    both(c,'ko','@body:"학생 한국어"',[])
    rows=cmd('FT.AGGREGATE','ko','@body:공부','GROUPBY',1,'@category','REDUCE','COUNT',0,'AS','total','DIALECT',2)
    assert rows[1:]==[['category','학습','total','4']],rows
    resp=cmd('FT.SEARCH','ko','@body:공부','HIGHLIGHT','FIELDS',1,'body','RETURN',1,'body','DIALECT',2)
    vals={k:v[1] for k,v in zip(resp[1::2],resp[2::2])}
    assert vals['doc:1']=='학생이 한국어를 <b>공부했다</b>',vals
    assert vals['doc:4']=='한국어 <b>공부했습니다</b>，사과를 먹었다',vals
    assert c.hget('doc:1','body')=='학생이 한국어를 공부했다'
    print('Grouped',rows,'highlight',vals,flush=True)
    write('7',ud.normalize('NFD','한국어를 공부했어요'))
    both(c,'ko','@body:공부',target+['doc:7'])
    both(c,'ko','@body:공부했어요',['doc:7'],'VERBATIM')
    c.hset('doc:7','body','운동했습니다')
    both(c,'ko','@body:공부',target)
    both(c,'ko','@body:운동',['doc:7'])
    c.delete('doc:7')
    both(c,'ko','@body:운동',[])
    # This prefix is empty. An asynchronous initial scan overlapping the
    # first HSET can temporarily double document frequency and skew BM25.
    create(c,'rank','r:','ko')
    c.hset('r:1','body','공부')
    c.hset('r:2','body','공부하다')
    for q,winner in [('공부','r:1'),('공부하다','r:2')]:
        resp=cmd('FT.SEARCH','rank',q,'WITHSCORES','NOCONTENT','DIALECT',2)
        assert resp[1]==winner and float(resp[2])>float(resp[4]),resp
    cmd('FT.ALTER','rank','SCHEMA','ADD','alt','TEXT','NOSTEM')
    c.hset('r:3','alt','공부하다')
    both(c,'rank','공부',['r:1','r:2'])
    both(c,'rank','공부하다',['r:1','r:2','r:3'])
    # Force a single expansion context to cross exact and stemming fields.
    both(c,'rank','@alt:공부하다 | @body:공부',['r:1','r:2','r:3'])
    both(c,'rank','@body:공부 | @alt:공부',['r:1','r:2'])
    both(c,'rank','@alt:공부 | @body:공부하다',['r:1','r:2'])
    both(c,'rank','@alt:'+ud.normalize('NFD','공부하다'),['r:3'])
    # Equal length/frequency variants share one posting. An exact spelling
    # must not also accumulate a second BM25 contribution for the same word.
    for idx,mixed in [('single',False),('mixed',True)]:
        prefix=idx+':'
        if mixed:
            create(c,idx,prefix,'ko')
        else:
            cmd('FT.CREATE',idx,'PREFIX',1,prefix,'LANGUAGE','ko','SKIPINITIALSCAN','SCHEMA','body','TEXT')
        for word in ('공부했다','공부합니다'):
            c.hset(prefix+word,'body',word)
        for q in ('공부했다','@body:공부했다','공부합니다'):
            resp=cmd('FT.SEARCH',idx,q,'WITHSCORES','NOCONTENT','DIALECT',2)
            assert resp[0]==2 and float(resp[2])==float(resp[4])>0,resp
            both(c,idx,q,[prefix+'공부했다',prefix+'공부합니다'])
        both(c,idx,'공부했다',[prefix+'공부했다'],'VERBATIM')
        cmd('FT.SYNUPDATE',idx,'g1','공부했다','익히다')
        for _ in range(500):
            if not int(info(c,idx)['indexing']) and docs(c,idx,'익히다'):
                break
            time.sleep(.01)
        both(c,idx,'공부했다',[prefix+'공부했다',prefix+'공부합니다'])
        both(c,idx,'익히다',[prefix+'공부했다'])
    print('Equal scores for equivalent inflections, exact matches and synonyms passed')
    create(c,'badinput','b:')
    for j,b in enumerate([b'hi\x00broken',b'a\xff',b'x'*1025+b'\0',b'x'*1048577]):
        c.hset('b:'+str(j),'body',b)
    assert int(info(c,'badinput')['num_docs'])==0
    both(c,'badinput','hi',[])
    print('Aliases, HASH, mixed fields, phrase, TAG, NOSTEM, VERBATIM, FILTER, PARAMS, scoring, updates and errors passed',flush=True)

def corpus(c,mode):
    totals=[]
    for stem in ('raw','domain'):
        rows=list(csv.DictReader((ROOT/'tests'/(stem+'-inputs.tsv')).open(encoding='utf-8'),delimiter='\t'))
        sets=defaultdict(list)
        prefix=stem+':'
        for r in rows:
            if r.get('target_family'):
                sets[r['target_family']].append(prefix+r['word'])
        create(c,stem,prefix,'korean' if mode=='direct' else 'english')
        if mode in ('syn3','synall'):
            for i,(word,keys) in enumerate(sets.items()):
                group=[word,word+'하다',word+'했다'] if mode=='syn3' else [k[len(prefix):] for k in keys]
                c.execute_command('FT.SYNUPDATE',stem,'g'+str(i),*group)
        for r in rows:
            c.hset(prefix+r['word'],'body',r['word'])
        assert int(info(c,stem)['num_docs'])==len(rows)
        tp=fp=held=checks=0
        for word,keys in sets.items():
            q=word+('*' if mode=='prefix' else '')
            ids=docs(c,stem,q)
            assert count(c,stem,q)==len(ids)
            tp+=len(set(ids)&set(keys))
            extra=set(ids)-set(keys)
            held+=int(prefix+'연구가' in extra)
            fp+=len(extra-{prefix+'연구가'})
            if mode=='direct':
                for key in keys:
                    both(c,stem,'@body:'+key[len(prefix):],keys)
                    checks+=1
        if mode=='direct':
            assert not fp and not held and tp==sum(map(len,sets.values()))
        totals.append(dict(mode=mode,dataset=stem,docs=len(rows),hits=tp,false_positives=fp,
                           ambiguous=held,reverse_queries=checks))
    print(json.dumps(totals,ensure_ascii=False),flush=True)
    return totals

if __name__=='__main__':
    invalid()
    results=[]
    for mode in ('default','prefix','syn3','synall','direct'):
        with server('direct' if mode=='direct' else 'baseline',configured=mode=='direct') as c:
            if mode=='direct':
                commands(c)
            results+=corpus(c,mode)
    (ROOT/'build/quality.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
