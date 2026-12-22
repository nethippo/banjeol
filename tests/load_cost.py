"""Small, serial, socket-based initialization benchmark on a Linux host."""
from statistics import median
from time import perf_counter_ns
from pathlib import Path
import json
from server import ROOT, server
from loading import create, check, ENTRIES


def rss_kib(c):
    pid = c.info('server')['process_id']
    status = Path(f'/proc/{pid}/status').read_text()
    return int(next(row for row in status.splitlines() if row.startswith('VmRSS:')).split()[1])


def sample(mode):
    with server(config={'load-mode':mode}) as c:
        check(c,mode,mode=='eager')
        before=rss_kib(c)
        start=perf_counter_ns()
        assert create(c)=='OK'
        first=(perf_counter_ns()-start)/1e6
        after=rss_kib(c)
        start=perf_counter_ns()
        assert create(c,'next')=='OK'
        second=(perf_counter_ns()-start)/1e6
        check(c,mode,True)
        return dict(mode=mode,entries=ENTRIES,before_kib=before,after_kib=after,
                    create_ms=first,reuse_ms=second)


if __name__=='__main__':
    samples=[]
    for i in range(10):
        for mode in (('eager','lazy') if i%2 else ('lazy','eager')):
            samples.append(sample(mode))
    for mode in ('eager','lazy'):
        print(mode, {key:round(median(row[key] for row in samples if row['mode']==mode),4)
                     for key in ('before_kib','after_kib','create_ms','reuse_ms')})
    (ROOT/'build/load_cost.json').write_text(json.dumps(samples,indent=2)+'\n')
