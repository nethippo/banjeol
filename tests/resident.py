"""Measure private Linux processes immediately before/after opening a dictionary.

Excludes the Python and library startup baseline. Supply the same --old and --new
as tokenbench.py. Layouts must already have been generated with make layouts.
"""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys

from contract import load_api
from tokenbench import LAYOUTS, ROOT


def memory():
    result = {}
    for file in ['status', 'smaps_rollup']:
        for line in Path('/proc/self', file).read_text().splitlines():
            key, _, value = line.partition(':')
            if key in ('Pss', 'Pss_Anon', 'VmRSS', 'VmHWM'):
                result[key] = int(value.split()[0])
    return result


def measure(lib, path):
    api = load_api(lib)
    filename = os.fsencode(path)
    entry = api.open
    # Warm the counter parser and sample it again before entering open.
    memory()
    before = memory()
    d = entry(filename)
    if not d:
        raise RuntimeError(f'Cannot load {path}')
    try:
        after = memory()
        fingerprint = api.fingerprint(d)
    finally:
        api.close(d)
    return dict(before=before, after=after, fingerprint=fingerprint,
                delta_kib={k: after[k] - before[k] for k in before})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', type=Path, required=True)
    parser.add_argument('--new', type=Path, required=True)
    parser.add_argument('--profile', choices=['bundled', 'lite', 'local'], default='bundled')
    parser.add_argument('--rounds', type=int, default=9)
    parser.add_argument('--out', type=Path, default=ROOT/'build/resident.json')
    args = parser.parse_args()
    rng = random.Random(20261223)
    names = ['old'] + LAYOUTS
    runs = {name: [] for name in names}
    for _ in range(args.rounds):
        rng.shuffle(names)
        for name in names:
            lib = args.old if name == 'old' else args.new
            layout = 'koa1' if name == 'old' else name
            path = ROOT/'build'/f'ko-{args.profile}-{layout}.bin'
            raw = subprocess.check_output([sys.executable, '-B', __file__, '--child', lib, path])
            runs[name].append(json.loads(raw))
    if len({row['fingerprint'] for block in runs.values() for row in block}) != 1:
        raise ValueError('Different profiles')
    medians = {}
    for name, rows in runs.items():
        medians[name] = {k: statistics.median(r['delta_kib'][k] for r in rows)
                         for k in rows[0]['delta_kib']}
        print(name, medians[name])
    args.out.write_text(json.dumps(dict(runs=runs, median_delta_kib=medians), indent=2) + '\n')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--child']:
        print(json.dumps(measure(*sys.argv[2:])))
    else:
        main()
