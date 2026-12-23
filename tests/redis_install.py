"""Exercise Redis installation on Linux using an isolated checkout and socket."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ARCH = 'amd64' if os.uname().machine == 'x86_64' else 'arm64'
ART = Path(os.environ.get('KO_ARTIFACTS', ROOT / f'build/linux-{ARCH}')).resolve()


def check(root):
    # No local dictionary inputs, developer builds or running services are needed.
    for folder in ('include', 'src', 'tools'):
        shutil.copytree(ROOT / folder, root / folder)
    (root / 'data').mkdir()
    (root / 'tests').mkdir()
    for name in ('Makefile', 'profile.json', 'data/ko-bundled.koa2', 'data/COPYING',
                 'data/seed.tsv', 'data/seed-guards.txt', 'data/rules.txt', 'data/pairs.txt',
                 'tests/contract.py', 'tests/raw-inputs.tsv', 'tests/domain-inputs.tsv'):
        shutil.copyfile(ROOT / name, root / name)
    prefix = root / 'fresh install'
    bundle = root / 'data/ko-bundled.koa2'

    def install(destination):
        return ['make', 'redis-install', f'KO_ARTIFACTS={ART}', f'REDIS_PREFIX={destination}']

    subprocess.run(['make', 'PROFILE=bundled', 'FORMAT=koa1', 'all'], cwd=root, check=True)
    subprocess.run(install(prefix), cwd=root, check=True)
    assert (root / 'build/ko.bin').read_bytes()[:4] == b'KOA1'
    assert (prefix / 'lib/ko.bin').read_bytes() == bundle.read_bytes()
    subprocess.run(['make', 'PROFILE=bundled', 'FORMAT=shared', 'all'], cwd=root, check=True)
    assert (root / 'build/ko.bin').read_bytes() == bundle.read_bytes()

    sock = root / 'redis.sock'

    def cli(*args):
        return subprocess.check_output([ART / 'bin/redis-cli', '-2', '--raw', '-s', sock, *args],
                                       text=True, timeout=5).strip().splitlines()

    conf = root / 'redis.conf'
    conf.write_text(f'include "{prefix / "banjeol.conf"}"\n')
    with subprocess.Popen([ART / 'bin/redis-server', conf, '--port', '0',
                           '--unixsocket', sock, '--dir', root, '--save', '', '--appendonly', 'no'],
                          cwd=root) as server:
        try:
            for _ in range(500):
                if sock.exists() or server.poll() is not None:
                    break
                time.sleep(.01)
            assert 'search_ko_loaded:0' in cli('INFO', 'search_ko')
            assert cli('FT.CREATE', 'idx', 'ON', 'HASH', 'LANGUAGE', 'ko',
                       'SCHEMA', 'body', 'TEXT') == ['OK']
            cli('HSET', 'one', 'body', '학생이 한국어를 공부했다')
            cli('HSET', 'two', 'body', '공부방')
            assert cli('FT.SEARCH', 'idx', '공부', 'NOCONTENT', 'DIALECT', '2') == ['1', 'one']
            assert cli('FT.AGGREGATE', 'idx', '공부하다', 'GROUPBY', '0', 'REDUCE', 'COUNT',
                       '0', 'AS', 'n', 'DIALECT', '2') == ['1', 'n', '1']
            status = cli('INFO', 'search_ko')
            assert 'search_ko_load_count:1' in status and 'search_ko_load_failures:0' in status
            assert f'search_ko_dictionary_bytes:{bundle.stat().st_size}' in status
        finally:
            server.terminate()
            try:
                server.wait(timeout=6)
            except subprocess.TimeoutExpired:
                server.kill()

    def rejected(command):
        result = subprocess.run(command, cwd=root, text=True, capture_output=True)
        assert result.returncode != 0
        return result.stderr

    assert 'File exists' in rejected(install(prefix))
    broken = bytearray(bundle.read_bytes())
    broken[-1] ^= 1
    bundle.write_bytes(broken)
    assert 'does not match' in rejected(install(root / 'bad'))
    assert not (root / 'bad').exists()
    print('KOA2 install, Redis queries, existing files and corrupt dictionary checks passed')


if __name__ == '__main__':
    os.environ.pop('REDIS_PROFILE', None)
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory))
