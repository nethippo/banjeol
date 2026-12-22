"""Aggregate medians of per-run statistics. p99 is computed within each run."""
import json
import sys
from pathlib import Path
from statistics import median

data=json.loads(Path(sys.argv[1]).read_text())
fields='search aggregate write mix_read mix_write'.split()
raw='total_index_memory_sz_mb inverted_sz_mb offset_vectors_sz_mb doc_table_size_mb rss used cpu_s reindex_ms fill_ms'.split()
names=raw+[f'{k}_{n}' for k in fields for n in ('p50_us','p95_us','p99_us','ops_s')]
print('bytes','mode',*names,sep='\t')
for size in sorted({r['size'] for r in data['rows']}):
    for mode in sorted({r['mode'] for r in data['rows']}):
        rows=[r for r in data['rows'] if r['mode']==mode and r['size']==size]
        assert len(rows)==data['rounds']
        stats=[median(r[k] for r in rows) for k in raw]
        stats+=[median(r[k][n] for r in rows) for k in fields for n in ('p50_us','p95_us','p99_us','ops_s')]
        print(size,mode,*(round(x,5) for x in stats),sep='\t')
