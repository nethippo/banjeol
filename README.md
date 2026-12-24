# 반절 · Banjeol

**한국어** · [English](README.en.md) · [Redis Search 결과 보고서 (English)](reports/redis-search/README.md) · [PDF](reports/redis-search/banjeol-redis-search-en.pdf)

**반절은 Redis Search에서 `공부`로 `공부를`과 `공부했다`를 찾고, `공부방`은 제외할 수 있게 하는 한국어 텍스트 분석기입니다.** 원문을 Redis HASH에 그대로 저장하고, 같은 검색 조건을 `FT.SEARCH`와 `FT.AGGREGATE`에 사용할 수 있습니다.

[Linux 바이너리](#linux-바이너리-다운로드) · [KOA2 다운로드](#koa2-다운로드) · [Linux 설치](#linux-설치) · [Docker 설치](#docker-설치) · [분석기만 실행하기](#분석기만-실행하기) · [Redis에서 검색하기](#redis에서-검색하기) · [서버 빌드](#서버-빌드) · [지원 범위](#지원-범위) · [실험 결과](#실험-결과)

> **시작 전에** · 한국어 인덱스에는 이 저장소의 [연동 패치](integration/redisearch-024cf2f51.patch)를 적용한 RediSearch가 필요합니다. `LANGUAGE ko`와 `search-ko-*`는 이 빌드에서 제공하는 기능입니다. 독립 분석기는 Redis 없이도 실행할 수 있습니다. **v1 사용자는 [재색인 안내](reports/tokenizer-v2/README.md)를 먼저 확인하십시오.**

> **사전 변경** · 새 기본값 `bundled`는 표제어 12,000개입니다. 기존 1,496표제어 v2 RDB를 복원하려면 `lite`를 선택하십시오. 사전을 변경할 때는 원본 HASH를 별도 서버에 재색인하십시오. [검증 결과와 이전 절차](reports/dictionary-profiles/README.md)를 참고하십시오.

## 왜 반절을 만들었나요?

쇼핑몰 상담 기록에서 `결제`를 검색하는 고객은 대개 “결제를 취소했어요”와 “카드로 결제했습니다”를 모두 보고 싶어 합니다. 공백으로 나눈 단어를 그대로 비교하면 조사와 어미 때문에 두 문장을 놓칠 수 있습니다. 접두어 검색은 범위가 너무 넓어질 때가 있습니다. 예를 들어 `공부*`는 장소를 뜻하는 `공부방`도 찾습니다.

반절은 문서와 질의에 같은 사전을 적용합니다. `공부했다`를 동사의 기본형인 `공부하다`로 바꿔 찾는 것만으로는 명사 `공부`와 연결되지 않습니다. 이 때문에 [검수한 명사·동사 19쌍](data/pairs.txt)에 한해 명사와 `하다` 동사를 양방향으로 확장합니다.

| 문서의 표현 | 반절이 처리하는 방식 | `공부`로 검색 |
|---|---|---|
| 공부 | 입력한 단어와 일치합니다. | 포함 |
| 공부를 | 사전에 등록된 조사 결합형에서 `공부`를 찾습니다. | 포함 |
| 공부했다 | `공부하다`를 찾고 `공부`와 연결합니다. | 포함 |
| 공부방 | 다른 단어로 유지합니다. | 제외 |

이 분석기를 [RediSearch 연동 코드](integration/redisearch/ko-banjeol.c)에서 직접 호출하도록 설계한 이유는 원문을 보존하면서 검색과 집계에 같은 규칙을 적용하기 위해서입니다. 색인할 때 원문 토큰과 표제어의 위치를 함께 기록하므로 검색 결과에서 **실제로 쓰인 표현**을 강조할 수 있습니다. 한국어를 쓰는 인덱스가 생길 때만 동적 라이브러리를 불러올 수 있어 다른 언어만 사용하는 서버는 사전을 미리 적재할 필요가 없습니다.

## Linux 바이너리 다운로드

**토큰화 규칙 v2는 같은 버전의 Search 모듈과 새 한국어 인덱스가 필요합니다.** [기존 GitHub 패키지](https://github.com/nethippo/banjeol/releases/tag/koa2-linux-1)는 v1입니다. 이전 모듈과 함께 복구용으로 보관하십시오. 업그레이드 전에 [이전 방법과 검증 결과](reports/tokenizer-v2/README.md)를 확인하십시오.

Ubuntu 24.04에서 아래 명령으로 현재 CPU용 패키지를 만들 수 있습니다. 설치 도구가 동봉된 KOA2 사전을 검증합니다. [서버 빌드](#서버-빌드)에서 만든 v2 모듈 경로를 지정하십시오.

~~~sh
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) exit 1 ;;
esac
bash tools/package_linux.sh
pkg="banjeol-koa2-linux-$arch"
tar -xzf "build/$pkg.tar.gz"
cd "$pkg"
sha256sum -c SHA256SUMS
python3 -B tools/redis_install.py --check
python3 -B tools/redis_install.py --module /path/to/direct.so --prefix "$PWD/redis-koa2-v2"
~~~

## KOA2 다운로드

Git, Make, C11 컴파일러와 Python 3을 준비합니다. 아래 명령으로 기본 브랜치 `main`을 복제하면 [KOA2 기본 사전](data/ko-bundled.koa2)과 [경량 사전](data/ko-lite.koa2)이 함께 내려옵니다. 소스 압축 파일을 받으셨다면 압축을 풀고 저장소 루트에서 `make redis-check`부터 실행하십시오.

```sh
git clone https://github.com/nethippo/banjeol.git
cd banjeol
make redis-check
```

사용할 소스의 `profile.json`에서 `tokenizer_version`이 2인지 확인하십시오. v1 체크아웃을 사용 중이면 먼저 v2 변경을 적용하십시오. 이전 버전 모듈은 설치 대상에서 제외됩니다.

`make redis-check`는 라이브러리를 빌드하고 사전 형식, 크기, [SHA-256](profile.json)과 [분석 결과](tests/contract.py)를 확인합니다. 정상이라면 **KOA2 shared · 12,000개 표제어 · 128,675개 검색 키 · 524,958바이트**인 `bundled` 사전을 사용합니다. 이후 설치와 로딩에는 사전 다운로드를 위한 네트워크 연결이 필요하지 않습니다.

경량 사전은 `make redis-check REDIS_PROFILE=lite`로 확인합니다. Linux 압축 패키지를 사용하시면 설치 명령에 `--profile lite`를 추가하십시오. `lite`는 표제어 1,496개, 검색 키 8,183개, 69,765바이트입니다.

- 처음 설치하시면 [서버 빌드](#서버-빌드)에서 한국어 패치를 적용한 모듈을 준비합니다.
- v2 분석기와 모듈을 함께 사용하십시오. [Linux 설치](#linux-설치) 또는 [Docker 설치](#docker-설치)를 참고하십시오.
- 기존 설치를 갱신할 때는 `profile.json`의 `format`이 `KOA2`인지 확인하고 라이브러리도 함께 갱신하십시오. 이전 KOA1 전용 라이브러리는 KOA2 파일을 읽을 수 없습니다.

## 분석기만 실행하기

Redis 없이 두 사전을 검사합니다. 경량 사전의 검색 키와 표제어·파생어 연결을 기본 사전과 비교하고, 마지막에는 기본 사전을 선택합니다. 파일이 같으면 `cmp`는 아무것도 출력하지 않습니다.

```sh
make check-profiles
make PROFILE=lite check
cmp data/ko-lite.koa2 build/ko.bin
make PROFILE=bundled FORMAT=shared check
cmp data/ko-bundled.koa2 build/ko.bin
```

<details>
<summary>한 문장을 직접 분석해 보기 · Linux와 macOS</summary>

저장소 루트에서 실행합니다. 출력은 차례대로 `학생`, `한국어`, `공부하다`입니다.

```sh
cat > build/try-ko.c <<'C'
#include "ko_api.h"
#include <stdio.h>
#include <string.h>

int main(void) {
    const KoApi *api = ko_get_api_v1();
    KoDictionary *dict = api->open("build/ko.bin");
    if (!dict) return 1;
    const char *s = "학생이 한국어를 공부했다";
    size_t pos = 0;
    KoTerm t;
    int status;
    while ((status = api->next(dict, s, strlen(s), &pos, 0, &t)) == KO_TERM) {
        const char *word = t.lemma ? t.lemma : t.surface;
        size_t len = t.lemma ? t.lemma_len : t.length;
        printf("%.*s\n", (int)len, word);
    }
    api->close(dict);
    return status == KO_END ? 0 : 1;
}
C
cc -std=c11 -Iinclude build/try-ko.c src/ko.c -o build/try-ko
./build/try-ko
```

[공개 API](include/ko_api.h)의 `next`는 토큰 하나와 원문 바이트 위치를 반환합니다. 미등록어는 `lemma`가 비어 있으므로 `surface`를 사용합니다. `lemma`와 `pair`는 사전을 닫기 전까지만 유효합니다.

</details>

분석기는 C11 라이브러리로 동작합니다. 사전 생성과 테스트에 Python을 사용하며, 실행 시 Redis, Python, Snowball을 요구하지 않습니다. [사전별 파일 크기와 호환성](#사전과-호환성)은 아래에서 확인할 수 있습니다.

## Redis에서 검색하기

한국어 지원 서버가 있으면 빈 테스트 인스턴스의 `redis-cli`에서 [문서 네 개 저장하기](#문서-네-개-저장하기)부터 실행하십시오. 처음 설치하신다면 [Docker 설치](#docker-설치)에서 로컬 이미지 `banjeol:demo`를 만든 뒤 아래 명령으로 실행하십시오. 호스트에 포트를 열지 않습니다.

```sh
docker run --name banjeol-demo --rm -d --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=64m banjeol:demo
docker exec -it banjeol-demo redis-cli -2 --raw
```

### 문서 네 개 저장하기

아래 예제에서는 빈 접두어에 새 문서를 넣습니다. 기존 문서를 색인할 때는 `SKIPINITIALSCAN`을 빼고 `FT.INFO`의 `indexing`이 0이 될 때까지 기다리십시오.

```redis
INFO search_ko
FT.CREATE bj:demo ON HASH PREFIX 1 bj:doc: LANGUAGE ko STOPWORDS 0 SKIPINITIALSCAN SCHEMA body TEXT category TAG
HSET bj:doc:1 body "학생이 한국어를 공부했다" category 학습
HSET bj:doc:2 body "한국어 공부를 시작했다" category 학습
HSET bj:doc:3 body "공부방" category 장소
HSET bj:doc:4 body "공부" category 메모
```

### 검색 범위 비교하기

```redis
FT.SEARCH bj:demo "@body:공부" LANGUAGE ko NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부하다" NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부했다" NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부" VERBATIM NOCONTENT DIALECT 2
FT.SEARCH bj:demo "@body:공부*" NOCONTENT DIALECT 2
```

| 검색 조건 | 예상 문서 번호 | 결과를 이렇게 해석할 수 있습니다 |
|---|---|---|
| `공부`, `공부하다`, `공부했다` | 1, 2, 4 | 같은 세 문서를 찾습니다. 검색어에 따라 순위는 달라질 수 있습니다. |
| `공부`와 `VERBATIM` | 4 | 질의 확장을 끄고 독립된 토큰만 찾습니다. |
| `공부*` | 1, 2, 3, 4 | 접두어가 같은 `공부방`까지 찾습니다. |

### 집계와 강조 표시 확인하기

```redis
FT.AGGREGATE bj:demo "@body:공부하다" LANGUAGE korean GROUPBY 1 @category REDUCE COUNT 0 AS n SORTBY 2 @n DESC DIALECT 2
FT.SEARCH bj:demo "@body:공부" HIGHLIGHT FIELDS 1 body RETURN 1 body DIALECT 2
```

집계 결과는 `학습` 2건과 `메모` 1건입니다. `bj:doc:1`에서는 `학생이 한국어를 <b>공부했다</b>`가 반환됩니다. 언어를 생략하면 인덱스의 기본 언어를 따릅니다. 이 빌드에서는 `ko`와 `korean`이 같은 언어를 가리킵니다.

```redis
CONFIG GET search-ko-*
INFO search_ko
FT.INFO bj:demo
```

초기 상태가 `lazy`인 빈 서버에서 첫 한국어 인덱스를 만들면 `search_ko_loaded`와 `search_ko_load_count`가 0에서 1이 됩니다. `search_ko_load_failures`는 0이어야 합니다. `FT.INFO`에서 `num_docs`가 4인지, 색인 오류가 없는지 확인합니다. 예제 컨테이너는 CLI를 종료한 뒤 `docker stop banjeol-demo`로 정리합니다. 임시 데이터도 함께 사라집니다.

## 서버 빌드

Ubuntu 24.04에서 아키텍처에 따라 빌드 경로를 선택합니다. Redis 서버 통합 검사는 ARM64에서 수행했고, Intel x64 분석기는 에뮬레이션 환경에서 단독 검증했습니다. 각 단계는 같은 셸에서 반절 저장소 루트를 기준으로 실행합니다.

1. [Redis 개발 빌드](https://github.com/redis/redis/commit/dce0c76d) 8.9.241의 `redis-server`와 `redis-cli`를 준비합니다. Redis 소스 디렉터리의 절대 경로를 `REDIS_SRC`로 설정합니다.
2. [고정한 RediSearch 버전의 빌드 안내](https://github.com/RediSearch/RediSearch/blob/024cf2f5133f93ce50c035915d0467b724dffdad/developer.md)를 따라 Rust, CMake, C/C++ 도구 등 의존성을 준비합니다. 통합 테스트에는 redis-py 8.2.1을 사용했습니다.
3. 비교용 원본 모듈을 먼저 보관한 다음 [적용 도구](integration/apply.sh)를 새 체크아웃에 한 번 실행합니다. 코드와 Rust FFI 헤더를 함께 적용하므로 헤더 재생성은 끕니다.

```sh
: "${REDIS_SRC:?Set REDIS_SRC to the Redis source directory}"
export PATH="$REDIS_SRC/src:$PATH"
export REDISEARCH_SRC="$PWD/../RediSearch-banjeol"
case "$(uname -m)" in
  x86_64) arch=amd64; rs_arch=x64 ;;
  aarch64) arch=arm64; rs_arch=aarch64 ;;
  *) echo "Supported Linux CPUs: x86_64, aarch64" >&2; exit 1 ;;
esac
export KO_ARTIFACTS="$PWD/build/linux-$arch"
mkdir -p "$KO_ARTIFACTS/bin"
git clone https://github.com/RediSearch/RediSearch.git "$REDISEARCH_SRC"
git -C "$REDISEARCH_SRC" checkout --detach 024cf2f5133f93ce50c035915d0467b724dffdad
git -C "$REDISEARCH_SRC" submodule update --init --recursive
export RS_MODULE="$REDISEARCH_SRC/bin/linux-$rs_arch-release/search-community/redisearch.so"
(cd "$REDISEARCH_SRC" && ./build.sh TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
cp "$RS_MODULE" "$KO_ARTIFACTS/baseline.so"
./integration/apply.sh "$REDISEARCH_SRC"
(cd "$REDISEARCH_SRC" && ./build.sh TESTS FORCE ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
cp "$RS_MODULE" "$KO_ARTIFACTS/direct.so"
(cd "$REDISEARCH_SRC" && ./build.sh RUN_UNIT_TESTS ENABLE_ASSERT=1 REDISEARCH_GENERATE_HEADERS=0)
```

`baseline.so`는 비교·복원 테스트용이고 `direct.so`는 한국어를 지원하는 모듈입니다. 다음 검사는 임시 유닉스 소켓에서 실행합니다.

```sh
cp "$REDIS_SRC/src/redis-server" "$REDIS_SRC/src/redis-cli" "$KO_ARTIFACTS/bin/"
make PROFILE=bundled FORMAT=shared check
python3 -B tests/redis_install.py
python3 -B tests/redis_profiles.py
python3 -B tests/loading.py
python3 -B tests/integration.py
python3 -B tests/examples.py
python3 -B tests/restore.py
python3 -B tests/tokenizer_v2.py
python3 -B tests/dictionary_encoding.py
python3 -B tests/load_cost.py
```

## Linux 설치

[KOA2 다운로드](#koa2-다운로드) 후 반절 저장소 루트에서 실행합니다. `KO_ARTIFACTS`는 패치한 `direct.so` 및 테스트에 사용할 `bin/redis-server`, `bin/redis-cli`가 있는 디렉터리입니다. [서버 빌드](#서버-빌드)를 마친 경우 같은 셸을 그대로 사용하십시오.

```sh
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) echo "Supported Linux CPUs: x86_64, aarch64" >&2; exit 1 ;;
esac
export KO_ARTIFACTS="${KO_ARTIFACTS:-$PWD/build/linux-$arch}"
make redis-install
cat build/redis-koa2/banjeol.conf
```

[설치 도구](tools/redis_install.py)는 새 디렉터리 `build/redis-koa2/`에 `lib/redisearch.so`, `lib/libbanjeol.so.1`, `lib/ko.bin`, `COPYING`, `banjeol.conf`를 준비합니다. 기본값은 `bundled`입니다. `build/ko.bin`에 남은 이전 사전이나 개인 확장 사전을 자동 선택하지 않습니다.

기존 1,496표제어 사전을 별도 경로에 설치하려면 `make redis-install REDIS_PROFILE=lite REDIS_PREFIX="$PWD/build/redis-koa2-lite"`를 사용하십시오.

**기존 Redis에 연결하려면** 서비스 계정이 읽을 수 있는 새 경로를 `make redis-install REDIS_PREFIX=/opt/banjeol/koa2-v2`처럼 지정해 한 번 설치합니다. 설치 경로에 쓰기 권한이 필요합니다. 설치 명령이 출력한 `include "/opt/banjeol/koa2-v2/banjeol.conf"` 한 줄을 대상 `redis.conf`에 넣으십시오. 기존 Search 모듈 로드 구문이 있다면 해당 구문을 교체하여 한 번만 로드합니다. 파일의 절대 경로와 [실험 기능 설정](#로딩-설정)을 검토한 뒤 계획한 시점에 재시작하십시오. 설치 도구는 실행 중인 서비스를 수정하거나 재시작하지 않습니다.

> **기존 인덱스 확인** · v1 한국어 인덱스가 있는 RDB는 사전이 같아도 v2에서 거부됩니다. 원래 환경을 보존하고 별도 v2 인스턴스에 HASH 원문으로 다시 색인하십시오. [이전 및 복귀 절차](reports/tokenizer-v2/README.md)를 참고하십시오.

**별도 서버로 시험하려면** 기본 설치 경로를 사용해 아래 명령을 실행합니다. 이 서버는 전용 유닉스 소켓만 사용하며 영속화를 끕니다.

```sh
run=$(mktemp -d)
"$KO_ARTIFACTS/bin/redis-server" "$PWD/build/redis-koa2/banjeol.conf" \
  --port 0 --unixsocket "$run/redis.sock" --dir "$run" --save "" --appendonly no \
  --daemonize yes --logfile "$run/redis.log"
for i in $(seq 1 100); do
  [ -S "$run/redis.sock" ] && break
  sleep 0.05
done
"$KO_ARTIFACTS/bin/redis-cli" -s "$run/redis.sock" -2 --raw
```

[문서 네 개 저장하기](#문서-네-개-저장하기)부터 실행하십시오. 첫 인덱스 생성 후 `INFO search_ko`에서 `search_ko_dictionary_entries:128675`, `search_ko_dictionary_bytes:524958`, `search_ko_load_failures:0`을 확인합니다. 시험을 마치면 **이 임시 소켓에 연결된 CLI에서만** `SHUTDOWN NOSAVE`로 종료합니다. 기동에 실패하면 `$run/redis.log`에서 경로, 파일 권한과 모듈 중복 로드 오류를 확인합니다. 서버가 실행 중이면 `CONFIG GET search-ko-*`로 실제 경로를 확인합니다.

`lite`를 설치한 경우 `search_ko_dictionary_entries:8183`과 `search_ko_dictionary_bytes:69765`가 표시됩니다.

## Docker 설치

[서버 빌드](#서버-빌드)에서 준비한 파일을 사용합니다. Ubuntu 베이스 이미지는 다이제스트로 고정하고 OpenSSL 등은 Ubuntu 패키지로 설치하므로 이미지 빌드에 네트워크가 필요합니다. 완성된 이미지는 네트워크가 격리된 환경에서 검사합니다.

```sh
make redis-check
context=$(mktemp -d)
bash docker/package.sh "$KO_ARTIFACTS" "$context"
docker build -t banjeol:demo "$context"
bash docker/smoke.sh banjeol:demo
bash docker/scores.sh banjeol:demo
```

## 로딩 설정

[예제 설정](docker/redis.conf)은 다음 경로를 사용합니다. 직접 설치할 때는 신뢰할 수 있는 파일의 절대 경로를 사용하십시오.

```conf
search-enable-unstable-features yes
search-ko-load-mode lazy
search-ko-library /opt/redis/lib/libbanjeol.so.1
search-ko-dictionary /opt/redis/lib/ko.bin
loadmodule /opt/redis/lib/redisearch.so
```

| 모드 | 로딩 시점과 실패 처리 |
|---|---|
| `lazy` (기본값) | 첫 한국어 인덱스 생성 또는 한국어 RDB 복원 시 동기적으로 로드합니다. 생성이 실패하면 파일을 복구한 후 재시도할 수 있습니다. |
| `eager` | 모듈이 시작할 때 로드합니다. 준비에 실패하면 초기화가 중단됩니다. |
| `disabled` | 분석기를 로드하지 않으며 한국어 인덱스 생성을 거부합니다. |

한 번 로드한 사전과 라이브러리는 프로세스에서 재사용합니다. 세 설정은 기동할 때 결정되며 `CONFIG GET`으로 확인할 수 있습니다. 설정 파일에 없는 경로는 `RS_KO_LIBRARY`, `RS_KO_DICTIONARY` 환경 변수로도 지정할 수 있습니다. 경로가 둘 다 비어 있으면 `lazy` 모드는 비활성화됩니다. 활성 모드에서 한 경로만 설정하거나 상대 경로를 지정하면 기동에 실패합니다. 실험 기능 설정은 다른 실험 기능에도 영향을 줍니다.

## 사전과 호환성

| 프로필 | 표제어 / 검색 키 | KOA1 | KOA2 shared |
|---|---:|---:|---:|
| `bundled` | 12,000 / 128,675 | 3,317,205 B | 524,958 B |
| `lite` | 1,496 / 8,183 | 190,764 B | 69,765 B |
| `local` | 12,000 / 128,672 | 3,317,139 B | 524,980 B |

- [기본 및 경량 사전](data/README.md)은 오프라인으로 사용할 수 있습니다. 경량 사전은 단독 빌드에서 `PROFILE=lite`, Redis 설치에서 `REDIS_PROFILE=lite`, 빈 Docker 빌드 디렉터리에서 `REDIS_PROFILE=lite bash docker/package.sh "$KO_ARTIFACTS" "$context"`로 선택합니다. 두 설정은 독립적이며 각각 `bundled`가 기본입니다.
- 이전 `local` 사전은 소스 디렉터리에 기존 `data/lexicon.tsv`와 `data/guards.txt`가 있어야 합니다. 해당 사전의 복원용 설치 명령은 `make redis-install REDIS_PROFILE=local REDIS_PREFIX="$PWD/build/redis-koa2-local"`입니다. 표제어 수가 같은 새 기본 사전으로 바꿀 때도 재색인이 필요합니다.
- 빌드 결과는 `build/ko.bin`과 Linux의 `build/libbanjeol.so.1` 또는 macOS의 `build/libbanjeol.1.dylib`입니다. [프로필](profile.json)에서 현재 체크아웃의 파일 크기와 SHA-256을 확인할 수 있습니다. RDB를 복원할 때 논리 지문이 다른 사전은 거부합니다. 매핑을 변경하는 경우 새 프로세스에서 새 인덱스를 만들고 원문에서 다시 색인하십시오.
- KOA2 라이브러리는 KOA1도 읽습니다. `make PROFILE=bundled compare`로 사전 형식 5개를 비교하거나 `layouts`로 파일만 만들 수 있습니다. `make PROFILE=bundled legacy`는 `build/ko-bundled-koa1.bin`을 별도로 만듭니다. `ko.bin` 자체를 KOA1로 만들려면 `make PROFILE=bundled FORMAT=koa1 check`를 사용하십시오. 생성기를 직접 호출할 때의 기본 형식은 KOA1입니다.
- 추가 검사는 `make PROFILE=bundled sanitize`, `make PROFILE=bundled callbench`, Linux GNU ld 환경의 `make PROFILE=bundled memory`로 실행합니다.

## 지원 범위

- 단일 노드, 메모리 기반 HASH의 TEXT 필드를 대상으로 검증했습니다. `NOSTEM` 필드는 표제어 확장을 생략합니다. 인용 구문, TAG, 접두어 검색은 각각의 검색 규칙을 따릅니다.
- 미등록어, 문맥에 따라 의미가 달라지는 `걸었다` 같은 표현은 보수적으로 처리합니다. 임의의 부분 문자열 검색이나 모든 한국어 단어의 형태소 분석은 지원하지 않습니다.
- JSON, 문서별 언어 변경, `NOFIELDS`, `PHONETIC`, 사용자 지정 `EXPANDER`는 지원 범위에서 제외합니다. AOF, 복제, 클러스터, 일반 배포판과의 한국어 RDB 호환성은 검증하지 않았습니다. [제한과 알려진 문제](REPORT.md)를 참고하십시오.

## 실험 결과

| 궁금한 점 | 읽어볼 자료 |
|---|---|
| 기본 사전과 경량 사전의 차이는 무엇인가요? | [12,000표제어 전환 검증](reports/dictionary-profiles/README.md) |
| 일반 검색, 접두어, 동의어와 결과가 어떻게 다른가요? | [영문 Redis Search 보고서](reports/redis-search/README.md) · [PDF](reports/redis-search/banjeol-redis-search-en.pdf) |
| 사전 크기와 요청 지연은 얼마나 달라졌나요? | [KOA2 최적화 결과](https://github.com/nethippo/banjeol/blob/930bd1d02c362af20997ab05c70be86dcbbfd88e/reports/koa2/README.md) |
| 표제어를 임베딩 입력에 추가하면 검색 순위가 달라지나요? | [한국어 연구 보고서](reports/korean-retrieval/README.md) · [영문 PDF](reports/korean-retrieval/banjeol-retrieval-en.pdf) · [LaTeX](reports/korean-retrieval/banjeol-retrieval-en.tex) |

`LANGUAGE ko`는 TEXT 필드의 분석 방식을 정합니다. 저장된 벡터는 그대로 유지됩니다. 벡터 실험에서 표제어를 추가한 경우에는 애플리케이션이 임베딩 입력을 별도로 만들었습니다.
