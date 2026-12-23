# banjeol (반절)

banjeol은 RediSearch의 한국어 HASH 인덱스에서 호출하는 C11 분석기입니다. 예를 들어 `공부`를 검색하면 `공부를`과 `공부했다`를 찾고, `공부방`은 제외합니다. 사전과 규칙으로 표제어를 찾고 [검수한 19개 명사](data/pairs.txt)에만 `하다` 파생어 확장을 적용합니다.

[독립 라이브러리](src/ko.c)는 Redis, Snowball, Python 런타임에 의존하지 않습니다. Redis에서 사용하려면 [연동 코드](integration/redisearch/ko-banjeol.c)를 적용한 RediSearch 빌드가 필요합니다. 이 저장소는 단일 노드 검증용입니다. [검증 결과와 한계](REPORT.md)와 [데이터 출처](data/README.md)를 확인해 주십시오.

[한국어 벡터 검색 연구 보고서](reports/korean-retrieval/README.md)에서 원문과 표제어를 조합한 네 가지 검색 방식을 비교했습니다. [영문 PDF](reports/korean-retrieval/banjeol-retrieval-en.pdf)와 [LaTeX 원고](reports/korean-retrieval/banjeol-retrieval-en.tex)도 제공합니다.

[메모리와 조회 성능 검증](reports/koa2/README.md)에 네 가지 KOA2 사전과 Redis 검색·집계 측정 결과를 정리했습니다. 확장 사전의 표제어 12,000개와 활용형을 유지하면서 파일 크기를 3,317,139B에서 524,980B로 줄였습니다.

## 처음 사용할 때 로드하기

[예제 설정](docker/redis.conf)은 아래 파일을 컨테이너 안에 배치합니다. 일반 설치 환경에서는 신뢰할 수 있는 관리자 소유 파일의 절대 경로로 바꿔 주십시오.

```conf
search-enable-unstable-features yes
search-ko-load-mode lazy
search-ko-library /opt/redis/lib/libbanjeol.so.1
search-ko-dictionary /opt/redis/lib/ko.bin
loadmodule /opt/redis/lib/redisearch.so
```

| 설정값 | 로딩 시점 | 실패 시 동작 |
| --- | --- | --- |
| `lazy` (기본값) | 첫 한국어 인덱스 생성 또는 한국어 인덱스가 포함된 RDB 복원 | 생성 명령에 오류를 반환합니다. 파일을 복구하면 다음 생성 시 재시도합니다. 호환되지 않는 RDB는 복원을 거부합니다. |
| `eager` | 모듈 초기화 | 분석기를 준비할 수 없으면 초기화에 실패합니다. |
| `disabled` | 로드하지 않음 | 한국어 인덱스를 생성할 수 없습니다. |

- 두 경로가 모두 비어 있으면 `lazy`는 `disabled`가 됩니다. 활성 모드에서 경로가 하나만 있거나 상대 경로이면 시작할 때 오류가 납니다. 설정 파일에 지정하지 않은 경로는 각각 `RS_KO_LIBRARY`, `RS_KO_DICTIONARY` 환경 변수에서 읽습니다.
- 세 `search-ko-*` 옵션은 기동 시 설정합니다. `CONFIG GET`으로 확인할 수 있고 `CONFIG SET`으로 바꿀 수 없습니다. `search-enable-unstable-features`는 다른 실험 기능에도 영향을 줍니다.
- 로드가 성공하면 프로세스에서 라이브러리와 사전을 재사용합니다. 첫 로딩은 동기식입니다. 한국어 인덱스가 있는 RDB로 시작하면 `lazy`에서도 복원 중에 로드합니다. 사전을 교체할 때는 새 프로세스와 새 인덱스를 준비해 원문에서 다시 색인해 주십시오.

## 직접 확인하기

아래 예시는 로컬에서 빌드한 Linux ARM64 이미지를 사용합니다. 이미지를 만드는 순서는 아래에 있습니다. 호스트 포트나 외부 네트워크를 사용하지 않으며 종료 시 시험 데이터가 사라집니다.

```sh
docker run --name banjeol-test --rm -d --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=64m banjeol:024cf2f51
docker exec -it banjeol-test redis-cli --raw
```

```redis
CONFIG GET search-ko-*
INFO search_ko
FT.CREATE idx ON HASH PREFIX 1 d: LANGUAGE ko SCHEMA body TEXT
HSET d:1 body "학생이 한국어를 공부했다"
HSET d:2 body "공부방"
HSET d:3 body "한국어 공부를 시작했다"
FT.SEARCH idx "공부" LANGUAGE ko NOCONTENT DIALECT 2
FT.AGGREGATE idx "공부하다" LANGUAGE korean GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2
INFO search_ko
```

검색 결과는 `d:1`, `d:3` 두 건이고 집계 `n`은 2입니다. 처음과 마지막 `INFO`에서 `search_ko_loaded`와 `search_ko_load_count`가 0에서 1로 바뀝니다. `search_ko_load_failures`는 실패 횟수입니다. 확인 후 `redis-cli`를 나와 `docker stop banjeol-test`를 실행합니다.

## 빌드와 검사

### 1. 분석기

C11 컴파일러, Make, Python 3을 사용합니다. 기본 사전과 테스트 입력은 저장소에 포함됩니다.

```sh
make PROFILE=bundled check
make PROFILE=bundled compare
make PROFILE=bundled sanitize
make PROFILE=bundled callbench
# Linux GNU ld
make PROFILE=bundled memory
```

결과는 `build/ko.bin` 및 Linux의 `build/libbanjeol.so.1` 또는 macOS의 `build/libbanjeol.1.dylib`입니다. [C API](include/ko_api.h)의 진입점은 `ko_get_api_v1`입니다. 로컬에 `data/lexicon.tsv`가 있으면 `make`는 `local` 프로필을 기본으로 선택합니다. 두 환경에서 같은 사전을 쓰려면 `PROFILE=bundled`를 지정하고 [해시](profile.json)를 비교하십시오.

기본 빌드는 KOA2의 `shared` 형식입니다. `make PROFILE=bundled layouts`는 비교용 파일 5개를 만듭니다. 새 라이브러리는 KOA1도 읽습니다. 이전 라이브러리와 함께 쓸 파일이 필요하면 `make PROFILE=bundled FORMAT=koa1 check`로 생성합니다. `make PROFILE=bundled legacy`는 현재 `ko.bin`을 유지하고 별도 `ko-bundled-koa1.bin`을 만듭니다. 생성기를 직접 호출하면 호환성을 위해 기본값은 `--format koa1`입니다.

### 2. RediSearch 연동

Linux에서 [검증한 RediSearch 커밋](https://github.com/RediSearch/RediSearch/commit/024cf2f5133f93ce50c035915d0467b724dffdad)의 빌드 의존성을 준비합니다. banjeol 루트에서 아래 명령을 실행합니다. 비교 시험을 위해 변경 전 모듈을 별도로 보관하십시오.

```sh
export REDISEARCH_SRC="$PWD/../RediSearch-banjeol"
git clone https://github.com/RediSearch/RediSearch.git "$REDISEARCH_SRC"
git -C "$REDISEARCH_SRC" checkout --detach 024cf2f5133f93ce50c035915d0467b724dffdad
git -C "$REDISEARCH_SRC" submodule update --init --recursive
./integration/apply.sh "$REDISEARCH_SRC"
(
  cd "$REDISEARCH_SRC"
  ./build.sh TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0
  ./build.sh RUN_UNIT_TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0
)
```

[적용 도구](integration/apply.sh)는 기준 커밋과 경로를 확인하고 호스트 패치를 적용한 뒤 `src/`에 `ko-banjeol.c`, `ko-banjeol.h`, `ko_api.h`를 설치합니다. 패치에는 Rust FFI 헤더도 포함됩니다. 이미 적용한 작업 트리에는 다시 실행하지 마십시오.

### 3. Redis 통합 검사와 Docker 이미지

Ubuntu 24.04 ARM64 및 redis-py 8.2.1로 검증했습니다. `KO_ARTIFACTS` 아래에 같은 환경에서 빌드한 `bin/redis-server`, `bin/redis-cli`, 변경 전 `baseline.so`, 변경 후 `direct.so`를 준비합니다. 테스트 서버는 임시 유닉스 소켓을 사용합니다.

```sh
export KO_ARTIFACTS="$PWD/build/linux-arm64"
make PROFILE=bundled check
python3 -B tests/loading.py
python3 -B tests/integration.py
python3 -B tests/examples.py
python3 -B tests/restore.py
python3 -B tests/load_cost.py
```

로컬에 `ubuntu:24.04` 이미지가 있으면 새 디렉터리에 패키지를 만들고 Docker로 확인하실 수 있습니다.

```sh
context=$(mktemp -d)
bash docker/package.sh "$KO_ARTIFACTS" "$context"
docker build --network=none --pull=false -t banjeol:024cf2f51 "$context"
bash docker/smoke.sh banjeol:024cf2f51
bash docker/scores.sh banjeol:024cf2f51
```
