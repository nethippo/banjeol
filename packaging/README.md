# Banjeol · KOA2 for Linux · tokenizer v2

[한국어 설치 안내](https://github.com/nethippo/banjeol/blob/main/README.md#linux-설치) · [English installation guide](https://github.com/nethippo/banjeol/blob/main/README.en.md#linux-installation)

Ubuntu 24.04용 반절 분석기 패키지입니다. `uname -m`이 `x86_64`이면 amd64, `aarch64`이면 arm64를 사용하십시오. 압축을 푼 디렉터리에서 파일 검증과 Python 3 테스트를 실행하십시오.

Choose amd64 for `x86_64` or arm64 for `aarch64`. Run the integrity checks and Python 3 tests from the extracted directory. The analyzer was built on Ubuntu 24.04.

```sh
sha256sum -c SHA256SUMS
python3 -B tools/redis_install.py --check
python3 -B tools/redis_install.py --check --profile lite
```

- `build/libbanjeol.so.1` — C11 한국어 분석기 / Korean analyzer with ABI v1
- `data/ko-bundled.koa2` — 기본 사전 / default, 12,000 headwords and 128,675 lookup keys
- `data/ko-lite.koa2` — 경량 사전 / lite, 1,496 headwords and 8,183 lookup keys
- `include/ko_api.h` — C API
- `data/COPYING` — 저작권 고지 / copyright notice

Redis 서버와 같은 CPU용 반절 패치 RediSearch 모듈은 별도로 준비하십시오. 아래 명령의 모듈 경로를 교체하고 출력된 `include` 구문을 `redis.conf`에 한 번만 적용하십시오. 기본 사전과 매핑이 다른 한국어 RDB를 복원할 때는 해당 RDB의 원래 사전이 필요합니다. 토큰화 v2 모듈만 사용하십시오. v1 한국어 인덱스는 별도 v2 서버에서 HASH 원문으로 다시 색인하십시오.

Supply Redis and a separately built Banjeol-patched RediSearch module for the same architecture. Replace the path below and add the printed `include` line to `redis.conf` once. Use a module with tokenizer v2 and the matching dictionary. Reindex v1 Korean data on a separate server from the original HASH records.

```sh
python3 -B tools/redis_install.py --module /path/to/direct.so --prefix "$PWD/redis-koa2"
```

기존 1,496표제어 v2 인덱스를 복원하려면 설치할 때 `--profile lite`를 추가하십시오. 이전 로컬 12,000표제어 사전과 새 기본 사전은 지문이 다릅니다. 사전을 바꾸실 때에는 원본 HASH를 별도 서버로 옮겨 재색인하십시오.

For v2 snapshots created with the previous 1,496-headword default, install with `--profile lite`. The former local 12,000-headword mapping and the new default also have different fingerprints. When changing mappings, rebuild the index from source HASH records on a separate instance.

```sh
python3 -B tools/redis_install.py --profile lite --module /path/to/direct.so --prefix "$PWD/redis-koa2-lite"
```

Both dictionaries are included. The analyzer runs without Python after installation.
