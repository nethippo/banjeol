"""Compare Banjeol Redis builds in disposable Linux processes over private Unix sockets.

KO_ARTIFACTS must contain bin/redis-server. A variant takes module, library,
dictionary in that order. The lean schema uses the new build with two sortable
fields. All query timings include redis-py, the socket and result decoding.
"""
import argparse
import hashlib
import json
import math
import os
import platform
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter_ns as now

import redis
from server import ART, info, server

INDEX = 'idx:ko:memory'
PREFIX = 'ko:memory:'
BATCH = 250
SIZES = (128, 512, 1024, 2048)
# The same synthetic fixture used for the 10,000-document memory experiment.
TOPICS = [
    ('학습', '한국어 수업', [
        '학생이 한국어를 공부했다.', '친구가 도서관에서 책을 읽었다.',
        '발음을 확인하고 문장을 따라 읽었다.', '수업이 끝나고 다음 강의를 신청했습니다.',
        '학생이 문법을 공부하고 낱말을 정리했다.', '선생님이 한국어를 가르쳤습니다.',
    ]),
    ('주문', '온라인 장보기', [
        '고객이 사과를 주문했다.', '할인을 적용한 뒤 카드로 결제했습니다.',
        '고객이 배송 정보를 확인했다.', '오전에 과일을 주문하고 오후에 받았다.',
        '장바구니에 식품을 담아 결제했어요.', '배달 기사가 주문 상품을 배송했다.',
    ]),
    ('여행', '여행 준비', [
        '가족이 제주도 숙소를 예약했다.', '공항에서 비행기 시간을 확인했습니다.',
        '학생이 박물관을 방문했다.', '친구가 기차를 예약하고 바다를 보았다.',
        '여행자는 미술관 입장권을 구매했다.', '호텔을 검색하고 객실을 예약했습니다.',
    ]),
    ('기술', '검색 서비스', [
        '개발자가 한국어 검색 기능을 개발했다.', '기술팀이 Redis 메모리를 확인했습니다.',
        '운영자가 서버의 기록을 검색했다.', '연구팀이 반도체를 연구하고 결과를 등록했다.',
        '개발자는 검색 속도를 측정했습니다.', '고객이 스마트폰을 사용했다.',
    ]),
    ('운동', '생활 체육', [
        '학생이 공원에서 운동했다.', '선수들이 경기장에 도착했습니다.',
        '친구가 자전거를 타고 운동했어요.', '저녁에 체육관을 예약했다.',
        '아이와 함께 수영을 배웠습니다.', '선수가 운동하고 심박수를 확인했다.',
    ]),
    ('상담', '서비스 문의', [
        '고객이 가입을 신청했다.', '사용자가 교환을 요청했습니다.',
        '상담원이 예약을 취소했다.', '상담원이 반품 접수를 확인하고 안내했어요.',
        '고객이 회원 정보를 등록했습니다.', '배송받은 상품을 반품하고 다시 주문했다.',
    ]),
    ('문화', '주말 문화생활', [
        '아이와 동물원을 구경했다.', '친구가 영화관을 검색하고 표를 예약했습니다.',
        '바이올린을 연주하고 노래를 불렀다.', '시민이 전시회에 참가했습니다.',
        '관객이 공연을 보고 후기를 남겼다.', '작가가 아름다운 풍경을 그렸습니다.',
    ]),
    ('일상', '생활 기록', [
        '아이가 사과를 먹었다.', '아침에 강아지와 산책했습니다.',
        '친구가 편의점에서 간식을 샀다.', '학생이 지하철을 타고 학교에 갔다.',
        '가족이 모여 밥을 먹었습니다.', '꽃이 예뻤고 날씨가 좋았다.',
    ]),
]


def corpus(count):
    rng = random.Random(6380)
    for i in range(1, count + 1):
        if (i - 1) % (BATCH * len(SIZES)) == 0:
            order = list(SIZES)
            rng.shuffle(order)
        size = order[((i - 1) // BATCH) % len(order)]
        r = random.Random(20261222 + i)
        category, title, sentences = TOPICS[i % len(TOPICS)]
        city = r.choice(['서울', '부산', '대전', '인천', '광주', '대구', '제주', '수원'])
        parts = list(sentences)
        r.shuffle(parts)
        base = (' '.join(parts) + ' ').encode()
        body = (base * (1 + size // len(base)))[:size].decode('utf-8', 'ignore')
        if not body.endswith('.'):
            body = body.rsplit(' ', 1)[0].rstrip('. ') + '.'
        body += ' ' * (size - len(body.encode()))
        assert len(body.encode()) == size
        yield PREFIX + f'{i:06d}', dict(id=i, title=title, body=body, category=category,
                                      city=city, amount=r.randrange(1, 200) * 100,
                                      rating=r.randint(1, 5), bytes=size)


def command_lines(lean):
    queries = {'miss': '메모리최적화실험미등록', 'noun': '학생', 'derived': '공부',
               'and': '(학생 한국어 공부하다)'}
    commands = {k: ('FT.SEARCH', INDEX, '@body:' + word, 'NOCONTENT', 'LIMIT', 0, 10,
                    'DIALECT', 2) for k, word in queries.items()}
    for field, q in [('city', '@body:결제'), ('bytes', '*')]:
        commands['group_' + field] = ('FT.AGGREGATE', INDEX, q, 'GROUPBY', 1, '@' + field,
                                      'REDUCE', 'COUNT', 0, 'AS', 'n', 'SORTBY', 2,
                                      '@n', 'DESC', 'DIALECT', 2)
    # Exercise losing direct access to a projected column in the lean schema.
    load = ('LOAD', 1, '@amount') if lean else ()
    commands['sum_amount'] = ('FT.AGGREGATE', INDEX, '@body:결제', *load, 'GROUPBY', 1,
                              '@city', 'REDUCE', 'SUM', 1, '@amount', 'AS', 'amount_sum',
                              'SORTBY', 2, '@amount_sum', 'DESC', 'DIALECT', 2)
    return commands


def create(c, name, prefix, lean):
    fields = ('id NUMERIC title TEXT body TEXT category TAG city TAG amount NUMERIC '
              'rating NUMERIC bytes NUMERIC').split()
    schema = []
    for field, kind in zip(fields[::2], fields[1::2]):
        schema.extend((field, kind))
        if field in ('bytes', 'city') or (not lean and kind != 'TEXT'):
            schema.append('SORTABLE')
    start = now()
    ok = c.execute_command('FT.CREATE', name, 'ON', 'HASH', 'PREFIX', 1, prefix,
                           'LANGUAGE', 'ko', 'STOPWORDS', 0, 'SKIPINITIALSCAN',
                           'SCHEMA', *schema)
    elapsed = (now() - start) / 1e6
    assert ok == 'OK'
    return elapsed


def memory(c, pid):
    m = c.info('memory')
    out = {'used_memory': m['used_memory']}
    for name, keys in [('status', ('VmRSS', 'VmHWM', 'RssAnon', 'RssFile')),
                       ('smaps_rollup', ('Rss', 'Pss', 'Pss_Anon', 'Pss_File'))]:
        try:
            lines = Path(f'/proc/{pid}/{name}').read_text().splitlines()
        except (PermissionError, FileNotFoundError):
            continue
        for line in lines:
            key, _, value = line.partition(':')
            if key in keys:
                out[key] = int(value.split()[0]) * 1024
    return out


def index_metrics(c, n):
    m = info(c, INDEX)
    assert not int(m['indexing']) and not int(m['hash_indexing_failures'])
    assert int(m['num_docs']) == n == c.dbsize()
    return {k: float(v) for k, v in m.items()
            if k.endswith('_mb') or k in ('num_docs', 'num_records', 'num_terms')}


def cpu(c):
    m = c.info('cpu')
    return m['used_cpu_sys'] + m['used_cpu_user']


def fill(c, rows):
    start_cpu, start = cpu(c), now()
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        with c.pipeline(transaction=False) as p:
            for key, fields in batch:
                p.hset(key, mapping=fields)
            assert p.execute() == [len(fields) for _, fields in batch]
    elapsed = (now() - start) / 1e9
    return dict(docs_s=round(len(rows) / elapsed), elapsed_s=elapsed, cpu_s=cpu(c) - start_cpu)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def check_results(c, commands, n):
    # Full result identity and BM25 score, independent of order within ties.
    result = {}
    for label, cmd in commands.items():
        if cmd[0] == 'FT.SEARCH':
            raw = c.execute_command(*cmd[:3], 'WITHSCORES', 'NOCONTENT', 'LIMIT', 0, n,
                                    'DIALECT', 2)
            pairs = list(zip(raw[1::2], map(float, raw[2::2])))
            assert len(pairs) == len(dict(pairs)) == raw[0]
            assert all(a[1] >= b[1] for a, b in zip(pairs, pairs[1:]))
            if label == 'miss':
                assert raw[0] == 0
            else:
                assert raw[0] > 0
            result[label] = [raw[0], digest(sorted(pairs))]
        else:
            raw = c.execute_command(*cmd)
            values = [float(row[3]) for row in raw[1:]]
            assert values == sorted(values, reverse=True)
            groups = sorted((row[1], float(row[3])) for row in raw[1:])
            if label == 'group_bytes':
                assert sum(v for _, v in groups) == n
            result[label] = groups
    return result


def percentiles(samples):
    samples.sort()
    n = len(samples)
    return dict(n=n, **{f'p{p}_us': round(samples[math.ceil(n * p / 100) - 1] / 1000, 2)
                        for p in (50, 95, 99)})


def elapsed_stats(count, seconds, cpu_seconds):
    return dict(ops_s=round(count / seconds), wall_s=seconds, cpu_s=cpu_seconds,
                cpu_us_op=round(cpu_seconds * 1e6 / count, 3))


def query(c, cmd, samples):
    for _ in range(32):
        c.execute_command(*cmd)
    # This is a fresh, private server. Isolate server-side histograms per query.
    c.config_resetstat()
    times = []
    start_cpu, start = cpu(c), now()
    for _ in range(samples):
        t = now()
        c.execute_command(*cmd)
        times.append(now() - t)
    elapsed = (now() - start) / 1e9
    cpu_seconds = cpu(c) - start_cpu
    server_times = c.info('latencystats').get('latency_percentiles_usec_' + cmd[0])
    stats = c.info('commandstats').get('cmdstat_' + cmd[0])
    assert stats and stats["calls"] == samples and server_times and "p95" in server_times
    return {**elapsed_stats(samples, elapsed, cpu_seconds), **percentiles(times),
            'commandstats': stats, 'server_us': server_times}


def mixed(c, commands, rows, samples, clients, phase):
    """Closed-loop clients, 80% search and aggregate, 20% indexed HSET."""
    begin = []
    gate = threading.Barrier(clients + 1, action=lambda: begin.append(now()), timeout=30)
    read_ops = [commands[k] for k in ('derived', 'noun', 'and', 'group_city')]

    def worker(worker_id):
        read_times, write_times = [], []
        # Reserve disjoint keys. Change whitespace each pass so Redis executes
        # an indexed update, preserving the analyzed terms and match counts.
        own = rows[worker_id::clients]
        write_count = 0
        with c.client() as conn:
            conn.ping()
            gate.wait()
            for i in range(worker_id, samples, clients):
                op = i % 5
                if op == 4:
                    cycle, slot = divmod(write_count, len(own))
                    key, fields = own[slot]
                    body = fields['body'] + ' ' * (2 * phase + 1 + cycle % 2)
                    write_count += 1
                    t = now()
                    conn.hset(key, 'body', body)
                    write_times.append(now() - t)
                else:
                    cmd = read_ops[op]
                    t = now()
                    conn.execute_command(*cmd)
                    read_times.append(now() - t)
            return now(), read_times, write_times

    with ThreadPoolExecutor(max_workers=clients) as pool:
        tasks = [pool.submit(worker, i) for i in range(clients)]
        start_cpu = cpu(c)
        gate.wait()
        results = [future.result() for future in tasks]
        cpu_seconds = cpu(c) - start_cpu
    elapsed = (max(end for end, _, _ in results) - begin[0]) / 1e9
    reads = [t for _, times, _ in results for t in times]
    writes = [t for _, _, times in results for t in times]
    assert len(reads) + len(writes) == samples
    return dict(read=percentiles(reads), write=percentiles(writes),
                **elapsed_stats(samples, elapsed, cpu_seconds))


def run(args, variant, repetition, rows, expected):
    module, lib, image = args.old if variant == 'old' else args.new
    lean = variant == 'lean'
    commands = command_lines(lean)
    options = {'load-mode': 'lazy', 'library': str(lib), 'dictionary': str(image)}
    # server() appends .so and accepts an absolute module path.
    with server(str(module.with_suffix('')), configured=False, config=options) as c:
        host = c.info('server')
        c.config_set('latency-tracking-info-percentiles', '50 95 99')
        pid = host['process_id']
        assert not c.dbsize() and not c.info('search_ko')['search_ko_loaded']
        res = dict(variant=variant, repetition=repetition, redis=host['redis_version'],
                   sortable=2 if lean else 6, before=memory(c, pid))
        res['first_ms'] = create(c, INDEX, PREFIX, lean)
        res['first'] = memory(c, pid)
        res['reuse_ms'] = create(c, 'second', 'unused:', lean)
        res['reuse'] = memory(c, pid)
        res['ko'] = c.info('search_ko')
        assert res['ko']['search_ko_load_count'] == 1
        assert res['ko']['search_ko_dictionary_bytes'] == image.stat().st_size
        res['fill'] = fill(c, rows)
        res['index'] = index_metrics(c, len(rows))
        res['filled'] = memory(c, pid)
        res['matches'] = check_results(c, commands, len(rows))
        if expected is not None and expected != res['matches']:
            raise AssertionError((variant, repetition, 'result mismatch', expected, res['matches']))
        log = f'round {repetition} {variant}'
        print(log, 'index MiB', round(res['index']['total_index_memory_sz_mb'], 3),
              'docs/s', res['fill']['docs_s'], 'init ms', round(res['first_ms'], 3), flush=True)
        res['queries'] = {}
        labels = args.cases[:]
        random.Random(repetition).shuffle(labels)
        for label in labels:
            result = query(c, commands[label], args.ops)
            res['queries'][label] = result
            print(log, label, 'p99 us', result['p99_us'], flush=True)
        res['mixed'] = {}
        for phase, clients in enumerate(args.clients):
            mix = mixed(c, commands, rows, args.ops, clients, phase)
            res['mixed'][str(clients)] = mix
            print(log, clients, 'clients', mix['ops_s'], 'ops/s', flush=True)
        res['end_index'] = index_metrics(c, len(rows))
        res['end_memory'] = memory(c, pid)
        assert c.info('search_ko')['search_ko_load_count'] == 1
        for label in ('miss', 'noun', 'derived', 'and'):
            assert c.execute_command(*commands[label])[0] == res['matches'][label][0]
        return res


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('--old', '--new'):
        parser.add_argument(flag, type=lambda x: Path(x).resolve(), nargs=3,
                            metavar=('MODULE.SO', 'LIBRARY', 'DICTIONARY'))
    parser.add_argument('--variants', choices=['old', 'new', 'lean'], nargs='+',
                        default=['old', 'new', 'lean'])
    parser.add_argument('--out', type=Path, default=Path('build/redis-perf.json'))
    parser.add_argument('--docs', type=int, default=int(os.getenv('KO_N', '10000')))
    parser.add_argument('--rounds', type=int, default=int(os.getenv('KO_ROUNDS', '5')))
    parser.add_argument('--ops', type=int, default=int(os.getenv('KO_K', '10000')))
    parser.add_argument('--clients', type=int, nargs='*', default=[1, 8, 32])
    parser.add_argument('--cases', nargs='*', choices=list(command_lines(False)),
                        default=list(command_lines(False)))
    args = parser.parse_args()
    if not __debug__:
        parser.error('Run without -O to retain correctness assertions')
    if (not 32 <= args.docs <= 100000 or args.ops < 5 or args.rounds < 1
            or any(not 1 <= n <= min(args.docs, args.ops) for n in args.clients)):
        parser.error('Require 32..100000 documents, >=5 ops, >=1 round, 1..min(docs,ops) clients')
    if not (ART / 'bin/redis-server').is_file():
        parser.error('Set KO_ARTIFACTS to a directory with bin/redis-server')
    data = dict(docs=args.docs, ops=args.ops, rounds=args.rounds, clients=args.clients,
                cases=args.cases, variants=args.variants, platform=platform.platform(),
                redis_py=redis.__version__, builds={}, runs=[])
    for variant in args.variants:
        paths = args.old if variant == 'old' else args.new
        if not paths or paths[0].suffix != '.so' or not all(p.is_file() for p in paths):
            parser.error(f'Missing module.so, library or dictionary for {variant}')
        data['builds'][variant] = {kind: hashlib.sha256(p.read_bytes()).hexdigest()
                                   for kind, p in zip(('module', 'library', 'dictionary'), paths)}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rows = list(corpus(args.docs))
    data['corpus_sha256'] = digest(rows)
    for repetition in range(1, args.rounds + 1):
        order = args.variants if repetition % 2 else reversed(args.variants)
        for variant in order:
            expected = data['runs'][0]['matches'] if data['runs'] else None
            row = run(args, variant, repetition, rows, expected)
            data['runs'].append(row)
            temp = args.out.with_name(args.out.name + '.part')
            temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
            temp.replace(args.out)


if __name__ == '__main__':
    main()
