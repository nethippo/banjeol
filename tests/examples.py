"""User-facing plan examples plus context, query-size and phrase controls."""
from integration import both
from server import *

with server() as c:
    cmd=c.execute_command
    idx='idx:ko:v2'
    assert cmd('FT.CREATE',idx,'ON','HASH','PREFIX',1,'article:','LANGUAGE','ko','STOPWORDS',0,'SKIPINITIALSCAN',
               'SCHEMA','body','TEXT','raw','TEXT','NOSTEM','category','TAG')=='OK'
    for i,text in enumerate(('한국어를 공부했다','공부','공부방'),1):
        c.hset('article:'+str(i),mapping={'body':text,'raw':text,'category':'학습' if i<3 else '장소'})
    for query,keys,opts in [('@body:공부',[1,2],[]),('@raw:공부',[2],[]),
                             ('@body:공부',[2],['VERBATIM']),('@body:공부*',[1,2,3],[]),
                             ('@body:"한국어를 공부했다"',[1],[]),('@body:"한국어 공부"',[],[])]:
        both(c,idx,query,['article:'+str(i) for i in keys],*opts)
        print(query,opts,cmd('FT.SEARCH',idx,query,*opts,'RETURN',1,'body','DIALECT',2))
    grouped=cmd('FT.AGGREGATE',idx,'@body:공부하다','LANGUAGE','ko','GROUPBY',1,'@category',
                'REDUCE','COUNT',0,'AS','total','DIALECT',2)
    assert grouped[1:]==[['category','학습','total','2']],grouped
    print('grouped',grouped)
    resp=cmd('FT.SEARCH',idx,'공부','SUMMARIZE','FIELDS',1,'body','HIGHLIGHT','DIALECT',2)
    assert resp[0]==2 and '<b>공부했다</b>' in str(resp),resp
    print('summarize',resp)
    expect_error(c,'FT.CREATE','bad','LANGUAGE','ko','SCHEMA','body','TEXT','PHONETIC','dm:en')
    expect_error(c,'FT.SEARCH',idx,'，'.join(['공부']*65),'DIALECT',2)
    expect_error(c,'FT.AGGREGATE',idx,'가'*342,'DIALECT',2)
    cmd('FT.CREATE','ctx','PREFIX',1,'phrase:','LANGUAGE','ko','STOPWORDS',0,'SKIPINITIALSCAN','SCHEMA','body','TEXT')
    for i,text in enumerate(('길을 걸었다','전화를 걸었다','한국어 연구가 필요하다','유명한 연구가','한국어를 연구했다')):
        c.hset('phrase:'+str(i),'body',text)
    for q in ('걷다','걸다','걸었다','연구','연구가','한국어 연구','한국어 연구가'):
        hits=docs(c,'ctx',q)
        assert len(hits)==count(c,'ctx',q)
        print('context',q,hits)
    both(c,'ctx','걸었다',['phrase:0','phrase:1'])
    both(c,'ctx','연구',['phrase:4'])
    both(c,'ctx','연구가',['phrase:2','phrase:3'])
