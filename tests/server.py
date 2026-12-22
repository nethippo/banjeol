"""Launch temporary servers on private Unix sockets only."""
from contextlib import contextmanager, nullcontext
import os
from pathlib import Path
import subprocess
import tempfile
import time
import redis

ROOT=Path(__file__).resolve().parents[1]
ART=Path(os.getenv("KO_ARTIFACTS",ROOT.parent)).resolve()
PROFILE={'RS_KO_LIBRARY':str(ROOT/'build/libbanjeol.so.1'),
         'RS_KO_DICTIONARY':str(ROOT/'build/ko.bin')}

@contextmanager
def server(module='direct',configured=True,enabled=True,extra=None,workspace=None,config=None):
    with (tempfile.TemporaryDirectory() if workspace is None else nullcontext(workspace)) as folder:
        path=Path(folder)
        env={k:v for k,v in os.environ.items() if k not in PROFILE}
        if configured:
            env.update(PROFILE)
        env.update(extra or {})
        command=[str(ART/'bin/redis-server'),'--port','0','--unixsocket',str(path/'redis.sock'),
                 '--dir',folder,'--save','','--appendonly','no','--logfile',str(path/'log'),
                 '--loadmodule',str(ART/(module+'.so'))]
        if enabled:
            command[1:1]=['--search-enable-unstable-features','yes']
        for name,value in (config or {}).items():
            command[1:1]=['--search-ko-'+name,value]
        p=subprocess.Popen(command,env=env)
        c=redis.Redis(unix_socket_path=str(path/'redis.sock'),decode_responses=True,
                      socket_timeout=10,protocol=2)
        try:
            for _ in range(500):
                if p.poll() is not None:
                    raise RuntimeError((path/'log').read_text()[-2600:])
                try:
                    if (path/'redis.sock').exists() and c.ping():
                        break
                except (redis.ConnectionError, redis.BusyLoadingError):
                    pass
                time.sleep(.01)
            else:
                raise TimeoutError('startup')
            yield c
            assert c.ping()
        finally:
            c.close()
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            if p.returncode not in (0,1,-15):
                print((path/'log').read_text()[-2500:])
                raise RuntimeError('unexpected redis-server exit',p.returncode)

def expect_error(c, *cmd):
    try:
        c.execute_command(*cmd)
    except redis.ResponseError as ex:
        return str(ex)
    raise AssertionError(cmd)

def info(c,idx):
    raw=c.execute_command('FT.INFO',idx)
    return dict(zip(raw[::2],raw[1::2]))

def docs(c,idx,q,*options):
    resp=c.execute_command('FT.SEARCH',idx,q,*options,'NOCONTENT','LIMIT',0,1000,'DIALECT',2)
    assert len(set(resp[1:]))==resp[0]==len(resp)-1,resp
    return sorted(resp[1:])

def count(c,idx,q,*options):
    ag=c.execute_command('FT.AGGREGATE',idx,q,*options,'GROUPBY',0,'REDUCE','COUNT',0,'AS','n','DIALECT',2)
    if len(ag)==1:
        assert ag==[0],ag
        return 0
    assert len(ag)==2 and ag[1][0]=='n',ag
    return int(ag[1][1])
