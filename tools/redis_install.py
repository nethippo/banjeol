"""Verify the KOA2 dictionary and stage the Redis Search module and analyzer."""
import argparse
from hashlib import sha256
import json
import mmap
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ('bundled', 'lite')


def dictionary(profile, work):
    if profile in SHIPPED:
        path = ROOT / 'data' / f'ko-{profile}.koa2'
    else:
        if not all((ROOT / name).is_file() for name in ('data/lexicon.tsv', 'data/guards.txt')):
            raise ValueError('REDIS_PROFILE=local requires both data/lexicon.tsv and data/guards.txt')
        path = work / 'ko-local.koa2'
        subprocess.run([sys.executable, '-B', ROOT / 'tools/compile_dict.py', path,
                        '--source', ROOT / 'data/lexicon.tsv', '--guards', ROOT / 'data/guards.txt',
                        '--format', 'shared'], check=True)
    spec = json.loads((ROOT / 'profile.json').read_text(encoding='utf-8'))['profiles'][profile]
    image = path.read_bytes()
    if (image[:4] != b'KOA2' or len(image) != spec['image_bytes']
            or int.from_bytes(image[4:8], 'little') != spec['keys']
            or int.from_bytes(image[16:20], 'little') != int(spec['fingerprint'], 16)
            or int.from_bytes(image[20:24], 'little') != 4  # KOA2 shared
            or int.from_bytes(image[24:28], 'little') != spec['heads']
            or sha256(image).hexdigest() != spec['sha256']):
        raise ValueError(f'{path} does not match the KOA2 {profile} profile in profile.json')
    print(f"KOA2 shared / {profile} / {spec['heads']} heads / {spec['keys']} keys / {len(image)} bytes / SHA-256 {spec['sha256']}",
          flush=True)
    return image


def check_arch(path):
    # ELF64 little-endian shared objects. Reject a cross-architecture mix before installation.
    with path.open('rb') as f:
        header = f.read(20)
    machine = platform.machine()
    expected = {'x86_64': 62, 'aarch64': 183}.get(machine)
    if (header[:6] != b'\x7fELF\x02\x01' or header[16:18] != b'\x03\0'
            or int.from_bytes(header[18:20], 'little') != expected):
        raise ValueError(f'{path} must be a Linux {machine} shared library')


def install(args, work):
    image = dictionary(args.profile, work)
    library = 'libbanjeol.1.dylib' if sys.platform == 'darwin' else 'libbanjeol.so.1'
    lib = ROOT / 'build' / library
    if sys.platform == 'linux':
        check_arch(lib)
    verified = work / 'ko.bin'
    verified.write_bytes(image)
    subprocess.run([sys.executable, '-B', ROOT / 'tests/contract.py', lib, verified], check=True)
    if args.check:
        return
    module = args.module.resolve(strict=True)
    dest = args.prefix.resolve()
    check_arch(module)
    # A legacy host accepts the ABI-v1 prefix without checking token boundaries.
    # Look for the INFO field in the ELF without executing a Redis module here.
    # This rejects unversioned builds. The host verifies the exact version at load.
    with module.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        if binary.find(b'ko_tokenizer_version\0') < 0:
            raise ValueError(f'{module} lacks tokenizer version support. Rebuild Search with the v2 patch.')
    if any(ch in str(dest) for ch in '\r\n"\\'):
        raise ValueError('Choose an installation path without quotes, backslashes or newlines')
    # Native installs reserve a fresh prefix. Docker supplies an empty context.
    dest.mkdir(parents=True, exist_ok=args.docker)
    if args.docker and any(dest.iterdir()):
        raise ValueError('Use an empty Docker build context')
    libs = dest / 'lib'
    libs.mkdir()
    for src, target, mode in [(lib, libs / library, 0o755),
                              (module, libs / 'redisearch.so', 0o755),
                              (verified, libs / 'ko.bin', 0o444),
                              (ROOT / 'data/COPYING', dest / 'COPYING', 0o444)]:
        shutil.copyfile(src, target)
        target.chmod(mode)
    if not args.docker:
        conf = dest / 'banjeol.conf'
        conf.write_text('search-enable-unstable-features yes\n'
                        'search-ko-load-mode lazy\n'
                        f'search-ko-library "{libs / library}"\n'
                        f'search-ko-dictionary "{libs / "ko.bin"}"\n'
                        f'loadmodule "{libs / "redisearch.so"}"\n', encoding='utf-8')
        print(f'Add this line to redis.conf before starting Redis:\ninclude "{conf}"')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    profiles = (*SHIPPED, 'local') if (ROOT / 'tools/compile_dict.py').is_file() else SHIPPED
    parser.add_argument('--profile', choices=profiles, default='bundled')
    parser.add_argument('--check', action='store_true', help='validate without installing')
    parser.add_argument('--prefix', type=Path, help='new installation directory')
    parser.add_argument('--module', type=Path, help='patched RediSearch module')
    parser.add_argument('--docker', action='store_true', help='use the container configuration')
    args = parser.parse_args()
    if not args.check and sys.platform != 'linux':
        parser.error('Build and install the Redis module on Linux')
    if not args.check and (not args.prefix or not args.module):
        parser.error('installation requires --prefix and --module')
    try:
        with tempfile.TemporaryDirectory() as work:
            install(args, Path(work))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Banjeol setup failed: {error}\n')


if __name__ == '__main__':
    main()
