"""Local UNIX socket, 1 round trip/operation. No customer data or remote endpoints."""
import json
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter_ns as now
from server import *
from preprocess import canonical

N=int(os.getenv('KO_N',600))
K=int(os.getenv('KO_K',1000))
R=int(os.getenv('KO_ROUNDS',3))
MODES=os.getenv('KO_MODES','base direct syn app en_base en_direct').split()
SIZES=list(map(int,os.getenv('KO_SIZES','50 500 5000').split()))

def sample(op,n):
    times=[]
    begin=now()
    for i in range(n):
        start=now()
        op(i)
        times.append(now()-start)
    elapsed=now()-begin
    times.sort()
    return {**{f'p{p}_us':round(times[math.ceil(p*n/100)-1]/1000,2) for p in (50,95,99)},
            'ops_s':round(n*1e9/elapsed)}

def payload(length,en,i):
    text='study research ordered results confirmed today school support working ' if en else (
        '공부 학생이 한국어를 공부했다 오늘 학교에서 결제했다 자료를 검색하고 예약을 확인했습니다 '
        '재고 회의 기록 담당자가 배송했습니다 ')
    body=(text*(length//len(text.encode())+2)).encode()
    tail=f' {i:06d}'.encode()
    s=body[:length-len(tail)].decode(errors='ignore')
    out=s+' '*(length-len(s.encode())-len(tail))+tail.decode()
    assert len(out.encode())==length
    return out

def cpu(c):
    m=c.info('cpu')
    return m['used_cpu_sys']+m['used_cpu_user']

def bench(mode,size,run):
    en=mode.startswith('en_')
    app=mode=='app'
    direct=mode.endswith('direct')
    q='study' if en else '공부'
    raw=[payload(size,en,i) for i in range(4*N)]
    with server('direct' if direct else 'baseline',configured=direct) as c:
        cmd=c.execute_command
        def create():
            cmd('FT.CREATE','idx','PREFIX',1,'d:','LANGUAGE','ko' if mode=='direct' else 'english',
                'STOPWORDS',0,'SCHEMA','normalized' if app else 'body','TEXT')
            if mode=='syn':
                cmd('FT.SYNUPDATE','idx','study','공부','공부했다','공부를','공부하다')
        create()
        def write(i):
            body=raw[i%(4*N)]
            if app:
                return c.hset('d:'+str(i%N),mapping={'body':body,'normalized':canonical(body)})
            return c.hset('d:'+str(i%N),'body',body)
        def read(i):
            return cmd('FT.SEARCH','idx',canonical(q) if app else q,'NOCONTENT','LIMIT',0,10,'DIALECT',2)
        def agg(i):
            return count(c,'idx',canonical(q) if app else q)
        t=now()
        for i in range(N):
            write(i)
        fill=(now()-t)/1e6
        assert read(0)[0]==agg(0)==N
        cmd('FT.DROPINDEX','idx')
        t=now()
        create()
        for _ in range(20000):
            m=info(c,'idx')
            if int(m['indexing'])==0 and int(m['num_docs'])==N:
                break
            time.sleep(.001)
        else:
            raise TimeoutError(m)
        rebuild=(now()-t)/1e6
        assert read(0)[0]==agg(0)==N
        metrics={k:float(m[k]) for k in ('total_index_memory_sz_mb','inverted_sz_mb','offset_vectors_sz_mb','doc_table_size_mb','num_records')}
        metrics.update(rss=c.info('memory')['used_memory_rss'],used=c.info('memory')['used_memory'])
        for i in range(80):
            read(i)
            agg(i)
            write(N+i)
        results={'mode':mode,'size':size,'round':run,'fill_ms':fill,'reindex_ms':rebuild,**metrics}
        start=cpu(c)
        for label,op in [('search',read),('aggregate',agg),('write',lambda i:write(N+80+i))]:
            results[label]=sample(op,K)
        gate=threading.Barrier(2)
        def race(op):
            gate.wait()
            return sample(op,K)
        with ThreadPoolExecutor(2) as pool:
            reader=pool.submit(race,read)
            writer=pool.submit(race,lambda i:write(N+80+K+i))
            results['mix_read']=reader.result()
            results['mix_write']=writer.result()
        results['cpu_s']=cpu(c)-start
        assert read(0)[0]==agg(0)==N
        return results

out=[]
for run in range(1,R+1):
    for size in SIZES:
        for mode in (MODES if run%2 else reversed(MODES)):
            row=bench(mode,size,run)
            out.append(row)
            print(run,size,mode,round(row['total_index_memory_sz_mb'],3),*[row[k]['p99_us'] for k in ('search','aggregate','write')],flush=True)
            (ROOT/'build/bench.json').write_text(json.dumps(dict(documents=N,samples=K,rounds=R,rows=out),indent=2)+'\n')
