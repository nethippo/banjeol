# Banjeol · KOA2 for Linux

[한국어 설치 안내](https://github.com/nethippo/banjeol/blob/main/README.md#linux-설치) · [English installation guide](https://github.com/nethippo/banjeol/blob/main/README.en.md#linux-installation)

Ubuntu 24.04용 반절 분석기 패키지입니다. `uname -m`이 `x86_64`이면 amd64, `aarch64`이면 arm64를 사용하십시오. 압축을 푼 디렉터리에서 파일 검증과 Python 3 테스트를 실행하십시오.

Choose amd64 for `x86_64` or arm64 for `aarch64`. Run the integrity checks and Python 3 tests from the extracted directory. The analyzer was built on Ubuntu 24.04.

```sh
sha256sum -c SHA256SUMS
python3 -B tools/redis_install.py --check
```

- `build/libbanjeol.so.1` — C11 한국어 분석기 / Korean analyzer with ABI v1
- `data/ko-bundled.koa2` — 기본 사전 / 1,496 headwords and 8,183 lookup keys
- `include/ko_api.h` — C API
- `data/COPYING` — 저작권 고지 / copyright notice

Redis 서버와 같은 CPU용 반절 패치 RediSearch 모듈은 별도로 준비하십시오. 아래 명령의 모듈 경로를 교체하고 출력된 `include` 구문을 `redis.conf`에 한 번만 적용하십시오. 기본 사전과 매핑이 다른 한국어 RDB를 복원할 때는 해당 RDB의 원래 사전이 필요합니다.

Supply Redis and a separately built Banjeol-patched RediSearch module for the same architecture. Replace the path below and add the printed `include` line to `redis.conf` once. Use the original dictionary when restoring a Korean RDB with different mappings.

```sh
python3 -B tools/redis_install.py --module /path/to/direct.so --prefix "$PWD/redis-koa2"
```

The analyzer runs without Python after installation. The extended 12,000-headword dictionary requires separate source data and a source checkout.
