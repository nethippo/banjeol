"""Exercise the real Redis configuration API, lazy initialization and failure paths."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import tempfile
import time
from contract import fingerprint
from server import PROFILE, count, docs, expect_error, info, server

LIB = PROFILE['RS_KO_LIBRARY']
DICT = PROFILE['RS_KO_DICTIONARY']
PATHS = {'library': LIB, 'dictionary': DICT}
IMAGE = Path(DICT).read_bytes()
ENTRIES = int.from_bytes(IMAGE[4:8], 'little')
PROFILE_ID = fingerprint(IMAGE)


def check(c, mode, loaded, failures=0, suppressed=0):
    expected = {
        'search_ko_load_mode': mode,
        'search_ko_tokenizer_version': 2 if loaded else 0,
        'search_ko_load_suppressed': suppressed,
        'search_ko_skipped_tokens': 0,
        'search_ko_invalid_inputs': 0,
        'search_ko_limit_errors': 0,
        'search_ko_loaded': int(loaded),
        'search_ko_load_count': int(loaded),
        'search_ko_load_failures': failures,
        'search_ko_abi_version': int(loaded),
        'search_ko_dictionary_entries': ENTRIES if loaded else 0,
        'search_ko_dictionary_bytes': len(IMAGE) if loaded else 0,
        'search_ko_dictionary_fingerprint': PROFILE_ID if loaded else 0,
    }
    assert c.info('search_ko') == expected, c.info('search_ko')
    modules = c.info('modules')
    assert all(modules.get(k) == v for k, v in expected.items()), modules
    assert c.config_get('search-ko-load-mode')['search-ko-load-mode'] == mode
    # Verify actual SO residency independently of the module's counters on Linux.
    pid = c.info('server')['process_id']
    maps = Path(f'/proc/{pid}/maps')
    if maps.exists():
        assert (str(Path(LIB).resolve()) in maps.read_text()) == loaded


def create(c, index='ko'):
    return c.execute_command('FT.CREATE', index, 'PREFIX', 1, 'd:', 'LANGUAGE', 'ko',
                             'SCHEMA', 'body', 'TEXT')


def exercise(c):
    for _ in range(500):
        if not int(info(c, 'ko')['indexing']):
            break
        time.sleep(.01)
    else:
        raise AssertionError('initial scan is still running')
    c.hset('d:1', 'body', '공부했다')
    assert docs(c, 'ko', '공부') == ['d:1']
    assert count(c, 'ko', '공부하다') == 1


def disabled():
    for configured, options in [(False, {}), (True, {'load-mode': 'disabled'}),
                                (False, {'load-mode': 'disabled', 'library': '/missing'})]:
        with server(configured=configured, config=options) as c:
            check(c, 'disabled', False)
            expect_error(c, 'FT.CREATE', 'ko', 'LANGUAGE', 'ko', 'SCHEMA', 'body', 'TEXT')
            check(c, 'disabled', False)
    print('disabled and implicit disabled without configuration passed')


def lazy():
    # Explicit settings take precedence over inherited environment paths.
    wrong = dict.fromkeys(PROFILE, '/missing')
    with server(config=PATHS, extra=wrong) as c:
        check(c, 'lazy', False)
        for k, v in PATHS.items():
            assert c.config_get('search-ko-'+k)['search-ko-'+k] == v
        for k, v in dict(PATHS, **{'load-mode': 'eager'}).items():
            msg = expect_error(c, 'CONFIG', 'SET', 'search-ko-'+k, v)
            assert 'immutable' in msg.lower(), msg
        c.execute_command('FT.CREATE','en','PREFIX',1,'en:','LANGUAGE','english','SKIPINITIALSCAN','SCHEMA','body','TEXT')
        c.hset('en:1', 'body', 'studied')
        assert docs(c, 'en', 'study') == ['en:1']
        expect_error(c, 'FT.SEARCH','en','공부','LANGUAGE','ko')
        expect_error(c, 'FT.CREATE','bad','LANGUAGE','ko','SCHEMA','body','INVALID')
        expect_error(c, 'FT.CREATE','bad','LANGUAGE','ko','NOFIELDS','SCHEMA','body','TEXT')
        check(c, 'lazy', False)
        ready = Barrier(8)
        def request(i):
            ready.wait(timeout=10)
            return create(c, 'ko' if not i else f'i{i}')
        with ThreadPoolExecutor(8) as pool:
            assert list(pool.map(request, range(8))) == ['OK'] * 8
        check(c, 'lazy', True)
        exercise(c)
        for index in ['ko']+[f'i{i}' for i in range(1,8)]:
            c.execute_command('FT.DROPINDEX', index)
        check(c, 'lazy', True)
        assert create(c)=='OK'
        check(c, 'lazy', True)
    with server(enabled=False) as c:
        expect_error(c,'FT.CREATE','ko','LANGUAGE','ko','SCHEMA','body','TEXT')
        check(c, 'lazy', False)
    print('lazy: config precedence, immutable paths, English isolation, 8 clients and reuse passed')


def existing_hashes():
    with server() as c:
        c.hset('d:1','body','공부했다')
        check(c,'lazy',False)
        assert create(c)=='OK'
        for _ in range(500):
            if not int(info(c,'ko')['indexing']) and docs(c,'ko','공부') == ['d:1']:
                break
            time.sleep(.01)
        else:
            raise AssertionError('initial index scan did not find d:1')
        assert count(c,'ko','공부하다') == 1
        check(c,'lazy',True)
    print('lazy indexing of pre-existing documents passed')


def eager():
    with server(configured=False, config={**PATHS, 'load-mode':'eager'}) as c:
        check(c, 'eager', True)
        assert create(c)=='OK'
        exercise(c)
        check(c, 'eager', True)
    print('eager preloading and reuse passed')


def failures():
    for key in ('library','dictionary'):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'missing'
            with server(config={key:str(path)}) as c:
                check(c,'lazy',False)
                for n in (1,2):
                    msg = expect_error(c,'FT.CREATE','ko','LANGUAGE','ko','SCHEMA','body','TEXT')
                    assert 'Banjeol' in msg
                    check(c,'lazy',False,n)
                    assert c.ping() and c.execute_command('FT._LIST') == []
                    path.write_bytes(b'bad')
                path.unlink()
                path.symlink_to(PATHS[key])
                assert create(c)=='OK'
                check(c,'lazy',True,2)
                path.unlink()
                exercise(c)
                check(c,'lazy',True,2)
    for options in [{'load-mode':'eager'}, {'library':LIB}, {'dictionary':DICT},
                    {'library':'relative.so','dictionary':DICT}]:
        try:
            with server(configured=False, config=options):
                raise AssertionError(options)
        except RuntimeError as exc:
            assert 'Invalid Banjeol' in str(exc), str(exc)
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp)/'corrupt'
        bad.write_bytes(IMAGE[:-1]+bytes([IMAGE[-1]^1]))
        with server(config={'dictionary':str(bad)}) as c:
            for i in range(10):
                expect_error(c,'FT.CREATE','ko','LANGUAGE','ko','SCHEMA','body','TEXT')
            check(c,'lazy',False,1,9)
            time.sleep(1.1)
            expect_error(c,'FT.CREATE','ko','LANGUAGE','ko','SCHEMA','body','TEXT')
            check(c,'lazy',False,2,9)
            good = Path(tmp)/'valid'
            good.write_bytes(IMAGE)
            good.replace(bad)
            assert create(c)=='OK'
            check(c,'lazy',True,2,9)
    print('10 consecutive failures, cooldown, delayed retry and atomic replacement passed')
    print('malformed startup paths, delayed missing/corrupt files, retry and reuse passed')


if __name__ == '__main__':
    disabled()
    lazy()
    existing_hashes()
    eager()
    failures()
    print('Loading checks passed', ENTRIES, len(IMAGE))
