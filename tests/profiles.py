"""Verify the shipped profiles without any private inputs."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from contract import check_stats, fingerprint, load_api
from koa2 import check_keys, legacy_mapping

ROOT = Path(__file__).resolve().parents[1]


def check(lib):
    api = load_api(lib)
    profiles = json.loads((ROOT / 'profile.json').read_text(encoding='utf-8'))
    assert profiles['default_profile'] == 'bundled' and api.tokenizer_version == 2
    mappings = {}
    for profile, expected in [('lite', (1496, 8183)), ('bundled', (12000, 128675))]:
        spec = profiles['profiles'][profile]
        path = ROOT / 'data' / f'ko-{profile}.koa2'
        image = path.read_bytes()
        assert sha256(image).hexdigest() == spec['sha256']
        assert len(image) == spec['image_bytes'] and image[:4] == b'KOA2'
        assert int.from_bytes(image[24:28], 'little') == spec['heads'] == expected[0]
        assert fingerprint(image) == int(spec['fingerprint'], 16)
        if profile == 'lite':
            assert spec['fingerprint'] == 'e12b5abd'  # original v2 snapshot compatibility
        with TemporaryDirectory() as tmp:
            legacy = Path(tmp) / 'ref.koa1'
            # Exercise the default command as well as the explicit lightweight build.
            args = [] if profile == 'bundled' else ['--profile', profile]
            subprocess.run([sys.executable, '-B', ROOT/'tools/compile_dict.py',
                            legacy, '--format', 'koa1', *args], check=True)
            data = legacy.read_bytes()
        assert sha256(data).hexdigest() == spec['koa1']['sha256']
        assert len(data) == spec['koa1']['image_bytes'] and fingerprint(data) == fingerprint(image)
        mapping = mappings[profile] = legacy_mapping(data)
        assert len(mapping) == spec['keys'] == expected[1]
        assert len({lemma for lemma, _ in mapping.values()}) == expected[0]
        d = api.open(bytes(path))
        assert d
        try:
            check_stats(api, d, image)
            check_keys(api, d, mapping)
        finally:
            api.close(d)
        for word, lemma in [('먹지', '먹다'), ('빨리', '빨리'), ('연구가', '연구가'),
                            ('연구가가', '연구가'), ('연구가를', '연구가')]:
            assert mapping[word.encode()] == (lemma.encode(), None), word
    lite, bundled = mappings['lite'], mappings['bundled']
    assert lite.items() <= bundled.items()
    assert '고객이'.encode() not in lite
    assert bundled['고객이'.encode()][0] == '고객'.encode()
    assert all(w.encode() not in bundled for w in ('발라당', '어버버'))
    print('All 8183 lite keys, lemmas and pairs preserved in bundled, including 5 restored keys')


if __name__ == '__main__':
    check(sys.argv[1])
