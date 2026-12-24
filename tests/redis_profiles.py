"""Verify both shipped maps with real Redis commands and disposable snapshots."""
from pathlib import Path
import tempfile

from server import ROOT, info, server
from tokenizer_v2 import both, create, put, wait_index

IMAGES = {k: str(ROOT / 'data' / f'ko-{k}.koa2') for k in ('bundled', 'lite')}
TEXT = ['빨리', '먹지', '연구가', '연구가가', '연구가를', '연구했다', '발라당', '어버버',
        '고객이 반도체를 주문했다', '학생이 바이올린을 연주하고 박물관을 방문했다']


def verify(c, profile):
    wait_index(c, 'idx', len(TEXT))
    state = c.info('search_ko')
    assert state['search_ko_tokenizer_version'] == 2 and state['search_ko_load_count'] == 1
    image = Path(IMAGES[profile]).read_bytes()
    assert state['search_ko_dictionary_fingerprint'] == int.from_bytes(image[16:20], 'little')
    assert state['search_ko_dictionary_entries'] == (128675 if profile == 'bundled' else 8183)
    assert int(info(c, 'idx')['hash_indexing_failures']) == 0
    for q, ids in [('빨리', [0]), ('먹다', [1]), ('먹지', [1]), ('연구가', [2, 3, 4]),
                   ('연구가가', [2, 3, 4]), ('연구가를', [2, 3, 4]), ('연구', [5]),
                   ('발라당', [6]), ('어버버', [7])]:
        both(c, 'idx', q, [f'p:{i}' for i in ids])
    for q, i in [('고객', 8), ('반도체', 8), ('연주하다', 9), ('박물관', 9)]:
        both(c, 'idx', q, [f'p:{i}'] if profile == 'bundled' else [])
    both(c, 'idx', '먹다', [], 'VERBATIM')
    both(c, 'idx', '연구가를', ['p:4'], 'VERBATIM')


def test_switch(source, target):
    config = {'dictionary': IMAGES[source]}
    other = {'dictionary': IMAGES[target]}
    with tempfile.TemporaryDirectory() as folder:
        with server(config=config, workspace=folder) as c:
            create(c, 'idx', 'p:', 'STOPWORDS', 0)
            for i, body in enumerate(TEXT):
                put(c, f'p:{i}', body)
            verify(c, source)
            assert c.save()
        with server(config=config, workspace=folder) as c:
            verify(c, source)
            data = {f'p:{i}': c.hgetall(f'p:{i}') for i in range(len(TEXT))}
        try:
            with server(config=other, workspace=folder):
                raise AssertionError('unexpected restore with mismatched dictionary')
        except RuntimeError as error:
            assert 'incompatible Korean analyzer profile' in str(error), error
        with server(config=other) as c:
            for key, fields in data.items():
                c.hset(key, mapping=fields)
            create(c, 'idx', 'p:', 'STOPWORDS', 0, scan=True)
            verify(c, target)
    print(source, '->', target, 'search, aggregate, same-profile restore, mismatch refusal and HASH reindex passed')


if __name__ == '__main__':
    test_switch('lite', 'bundled')
    test_switch('bundled', 'lite')
