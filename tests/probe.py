from server import *
with server() as c:
    cmd=c.execute_command
    print(cmd('FT.CREATE','idx','ON','HASH','PREFIX',1,'doc:','LANGUAGE','ko','STOPWORDS',0,
              'SCHEMA','body','TEXT','raw','TEXT','NOSTEM','tag','TAG'))
    for i,text in enumerate(['학생이 한국어를 공부했다','공부','공부방','공부하는','공부하다','공부를','공부 공부를 공부했다','연구가']):
        c.hset('doc:'+str(i),mapping={'body':text,'raw':text,'tag':text})
    print(info(c,'idx')['index_definition'])
    for q in ['공부','@body:공부','@raw:공부','공부하다','공부했다','공부한','학생 한국어 공부','학생，한국어','@body:공부*','연구','연구가']:
        print(q,docs(c,'idx',q),count(c,'idx',q))
    print(cmd('FT.SEARCH','idx','공부','WITHSCORES','HIGHLIGHT','FIELDS',1,'body','DIALECT',2))
    print(cmd('FT.EXPLAIN','idx','공부','DIALECT',2))
