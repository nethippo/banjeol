"""Randomized, paired token benchmarks. Requires make layouts. The default baseline uses KOA1.

Example:
    python3 -B tests/tokenbench.py --profile bundled --old /tmp/base.so.1 \
        --new build/libbanjeol.so.1 --out build/tokenbench.json

The optional --demo input is a JSON list of objects with kind and text fields.
This benchmark checks counts and fingerprints. Use make compare to test outputs.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shlex
import statistics
import struct
import subprocess
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
LAYOUTS = ['koa1', 'utf8', 'u16', 'suffix', 'shared']


def surfaces(path):
    data = path.read_bytes()
    magic, n, size, _ = struct.unpack_from('<4sIII', data)
    if magic != b'KOA1' or size != len(data) - 16 or not 0 < n <= size // 14:
        raise ValueError(f'Invalid KOA1 reference {path}')
    start = 16 + 4 * n
    for offset, in struct.iter_unpack('<I', data[16:start]):
        pos = start + offset + 8
        yield data[pos + 1:pos + 1 + data[pos]].decode('utf-8')


def corpus(image, rng, demo):
    words = list(surfaces(image))
    known = set(words)
    rng.shuffle(words)
    short = [w for w in words if len(w) <= 5]
    unknown = []
    for word in short:
        candidate = word[:-1] + chr(rng.randint(0xac00, 0xd7a3))
        if candidate not in known:
            unknown.append(candidate)
    inputs = {
        'repeated': '공부 공부했다 학교를 결제했어요 좋았다 예약한 강아지가 공부방 검색하다 사용했다 배송 서울역'.split(),
        'hits': short, 'unknown': unknown, 'allkeys': words,
        'nfd': [unicodedata.normalize('NFD', w) for w in short],
        'repeat303': [],
    }
    for name in ['domain', 'raw']:
        with (ROOT / 'tests' / f'{name}-inputs.tsv').open(encoding='utf-8') as f:
            inputs['repeat303'].extend(row['word'] for row in csv.DictReader(f, delimiter='\t'))
    if demo:
        rows = json.loads(demo.read_text(encoding='utf-8'))
        inputs['demo68'] = [r['text'] for r in rows if r['kind'] == 'sentence']
        if len(inputs['demo68']) != 68:
            raise ValueError('Expected 68 complete sentences')
    return inputs


def pack(path, items):
    data = [item.encode('utf-8') for item in items]
    if not data or not all(data):
        raise ValueError(f'Empty input in {path.name}')
    with path.open('wb') as out:
        out.write(struct.pack('=II', len(data), sum(map(len, data))))
        out.write(struct.pack(f'={len(data)}I', *map(len, data)))
        out.writelines(data)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summary(runs):
    median = statistics.median
    result = {}
    for name, cases in runs.items():
        samples = [r for rows in cases.values() for r in rows]
        values = dict(dlopen_us=median(r['dlopen_us'] for r in samples),
                      open_ms=median(r['open_ms'] for r in samples), cases={})
        for key, rows in cases.items():
            times = [ns for row in rows for ns in row['ns']]
            values['cases'][key] = dict(median_ns=median(times), min_ns=min(times),
                                        max_ns=max(times), batches=len(times),
                                        hit_rate=rows[0]['hits'] / rows[0]['tokens'])
        result[name] = values
    return result


def run(args, folder):
    temp = Path(folder)
    exe = temp / 'tokenbench'
    build = [*shlex.split(os.getenv('CC', 'cc')), '-std=c11', '-Os', '-Wall', '-Wextra',
             '-Wpedantic', '-Werror', '-I', ROOT / 'include', ROOT / 'tests/tokenbench.c',
             '-ldl', '-o', exe]
    subprocess.run(build, check=True)
    reference = args.build / f'ko-{args.profile}-koa1.bin'
    old_image = args.build / f'ko-{args.profile}-{args.old_layout}.bin'
    targets = {'old': (args.old.resolve(), old_image)}
    targets.update({name: (args.new.resolve(), args.build / f'ko-{args.profile}-{name}.bin')
                    for name in args.layouts})
    rng = random.Random(args.seed)
    inputs = corpus(reference, rng, args.demo)
    cases = args.cases or list(inputs)
    if len(set(cases)) != len(cases) or not set(cases) <= set(inputs):
        raise ValueError(f'Choose unique cases from {list(inputs)}')
    for key in cases:
        pack(temp / key, inputs[key])
    runs = {name: {key: [] for key in cases} for name in targets}
    data = dict(platform=platform.platform(), seed=args.seed, profile=args.profile,
                rounds=args.rounds, items=args.items, batches=args.batches,
                images={name: dict(library_sha256=sha(lib), image_sha256=sha(image),
                                   image_bytes=image.stat().st_size)
                        for name, (lib, image) in targets.items()},
                inputs={k: dict(count=len(inputs[k]), sha256=sha(temp / k)) for k in cases},
                order=[], runs=runs)
    expected = {}
    for block in range(args.rounds):
        key_order = cases[:]
        rng.shuffle(key_order)
        for key in key_order:
            order = list(targets)
            rng.shuffle(order)
            data['order'].append(dict(block=block + 1, case=key, variants=order))
            for name in order:
                lib, image = targets[name]
                cmd = [exe, lib, image, temp / key, str(args.items), str(args.batches)]
                sample = json.loads(subprocess.check_output(cmd, text=True))
                check = [sample[field] for field in ('fingerprint', 'tokens', 'hits', 'output_bytes')]
                if check != expected.setdefault(key, check):
                    raise ValueError(f'Unexpected counts or fingerprint for {name} {key}')
                if key in ('hits', 'allkeys', 'nfd') and sample['hits'] != sample['tokens']:
                    raise ValueError(f'Failed lookup in {name} {key}')
                if key == 'unknown' and sample['hits']:
                    raise ValueError(f'Unexpected match in {name} {key}')
                runs[name][key].append(sample)
            print(block + 1, key, *(f"{k}={statistics.median(runs[k][key][-1]['ns']):.2f}"
                                   for k in targets), 'ns/token', flush=True)
        data['summary'] = summary(runs)
        partial = args.out.with_name(args.out.name + '.part')
        partial.write_text(json.dumps(data, indent=2) + '\n')
        partial.replace(args.out)
    print('layout bytes open_ms', *cases)
    for name, values in data['summary'].items():
        print(name, data['images'][name]['image_bytes'], round(values['open_ms'], 4),
              *(round(values['cases'][k]['median_ns'], 2) for k in cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', required=True, type=Path)
    parser.add_argument('--old-layout', choices=LAYOUTS, default='koa1',
                        help='use shared to compare runtime versions against identical KOA2 data')
    parser.add_argument('--new', required=True, type=Path)
    parser.add_argument('--profile', choices=['bundled', 'lite', 'local'], default='bundled')
    parser.add_argument('--build', type=Path, default=ROOT / 'build')
    parser.add_argument('--out', type=Path, default=ROOT / 'build/tokenbench.json')
    parser.add_argument('--demo', type=Path)
    parser.add_argument('--layouts', nargs='+', choices=LAYOUTS, default=LAYOUTS)
    parser.add_argument('--seed', type=int, default=20261223)
    parser.add_argument('--rounds', type=int, default=5)
    parser.add_argument('--items', type=int, default=300000)
    parser.add_argument('--batches', type=int, default=3)
    parser.add_argument('--cases', nargs='+', help='repeated hits unknown allkeys nfd repeat303 demo68')
    args = parser.parse_args()
    if args.rounds < 1 or not 1 <= args.items <= 100000000 or not 1 <= args.batches <= 1000:
        parser.error('Require positive rounds, 1..10^8 items and 1..1000 batches')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        run(args, folder)


if __name__ == '__main__':
    main()
