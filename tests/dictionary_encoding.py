"""Compile and select identical UTF-8 data under each available native locale."""
import locale
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run():
    with TemporaryDirectory() as folder:
        work = Path(folder)
        (work / 'data').mkdir()
        for name in ('compile_dict.py', 'select.py', 'koa2.py'):
            dest = work / 'tools' / name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / 'tools' / name, dest)
        for name in ('seed.tsv', 'seed-guards.txt', 'pairs.txt', 'rules.txt', 'ko-bundled.koa2'):
            shutil.copyfile(ROOT / 'data' / name, work / 'data' / name)
        shutil.copyfile(ROOT/'profile.json', work/'profile.json')
        for group in ('core', 'extension'):
            (work/'data'/f'conversation-{group}.txt').write_text('공부\n공부하다\n', encoding='utf-8')
        (work/'sample.tsv').write_text('1\t공부\t명사\t\n2\t공부하다\t동사\t공부했다\n'
                                       '3\t공부를\t명사\t\n', encoding='utf-8')
        reference = None
        seen = set()
        for name in ('C', 'ko_KR.CP949', 'ko_KR.UTF-8', 'C.UTF-8', 'en_US.UTF-8'):
            try:
                locale.setlocale(locale.LC_CTYPE, name)
            except locale.Error:
                continue
            env = dict(os.environ, LC_ALL=name, PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')
            def execute(*cmd):
                return subprocess.check_output([sys.executable, '-B', '-X', 'warn_default_encoding',
                                                '-W', 'error::EncodingWarning', *cmd], env=env, cwd=work)
            enc = execute('-c', 'import locale; print(locale.getencoding())').strip().decode('ascii')
            if enc in seen:
                continue
            seen.add(enc)
            execute('tools/compile_dict.py', 'out.bin', '--format', 'shared')
            execute('tools/compile_dict.py', 'lite.bin', '--format', 'shared', '--profile', 'lite')
            assert (work/'lite.bin').read_bytes() == (ROOT/'data/ko-lite.koa2').read_bytes()
            execute('tools/select.py','sample.tsv','filtered.tsv','--guards','guards.txt')
            execute('tools/select.py','sample.tsv','full.tsv','--full')
            result = [(work/n).read_bytes() for n in ('out.bin','filtered.tsv','guards.txt','full.tsv')]
            assert result[0] == (ROOT/'data/ko-bundled.koa2').read_bytes()
            assert '공부를'.encode() in result[2], result[2]
            if reference is None:
                reference = result
            assert result == reference
            print(name, enc, 'UTF-8 dictionary, selection and guard bytes match')
        assert seen


if __name__ == '__main__':
    run()
