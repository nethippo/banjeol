# 사전과 시험 자료

## 배포 사전

[Redis Search 설치](../README.md#koa2-다운로드)와 단독 빌드에서는 `bundled`가 기본입니다. [영문 설치 안내](../README.en.md#download-koa2)와 [이전 절차](../reports/dictionary-profiles/README.md)를 참고하십시오. 두 사전은 모두 KOA2 shared 형식이며 별도 다운로드가 필요 없습니다.

| 프로필 | 표제어 | 검색 키 | 바이트 | 논리 지문 |
|---|---:|---:|---:|---|
| [기본 bundled](ko-bundled.koa2) | 12,000 | 128,675 | 524,958 | `c38db143` |
| [경량 lite](ko-lite.koa2) | 1,496 | 8,183 | 69,765 | `e12b5abd` |

[기본 규칙](rules.txt)은 기존 한국어 프로젝트의 `korean/core.txt` 및 `korean/rules.py`에서 분리했습니다. [기존 고지와 자료 출처](COPYING)를 함께 보관합니다. [추가 표기](seed.tsv), [보호 표기](seed-guards.txt), [명사와 하다 연결 목록](pairs.txt)으로 경량 사전을 생성합니다.

기본 사전은 아래의 기존 로컬 12,000표제어 사전에 경량 사전의 모든 검색 키를 반영했습니다. 활용형과 파생어가 없는 `발라당`과 `어버버`는 원문으로 검색되며, 표제어 자리는 `빨리`와 `연구가`에 배정했습니다. `연구가가`와 `연구가를`은 `연구가`로 연결합니다. `먹지`는 경량 사전과 동일하게 `먹다`로 연결하므로 동음이의 명사와 구별하지 않습니다. [컴파일러](../tools/compile_dict.py)는 그 밖의 보호 표기와 복수 원형이 충돌하는 활용형을 걸러 냅니다.

## 검증과 재생성

[프로필](../profile.json)에 기록한 크기·지문·SHA-256과 [일반 입력](../tests/raw-inputs.tsv) 및 [업무 입력](../tests/domain-inputs.tsv) 303건을 검사합니다. `make check-profiles`는 두 사전의 모든 키와 경량 사전의 호환성도 확인합니다.

```sh
make check-profiles redis-check
make REDIS_PROFILE=lite redis-check
make PROFILE=lite check
cmp build/ko.bin data/ko-lite.koa2
make check
cmp build/ko.bin data/ko-bundled.koa2
```

일반 빌드는 저장소의 기본 KOA2 파일을 SHA-256으로 검증한 뒤 사용합니다. 다른 레이아웃도 이 파일로 생성할 수 있습니다. 원본부터 다시 만들려면 아래의 로컬 입력 두 파일을 별도로 준비하고 다음과 같이 비교합니다. 생성기를 직접 실행할 때는 `--format shared`를 생략하면 KOA1이 생성됩니다.

```sh
mkdir -p build
python3 -B tools/compile_dict.py build/verified.koa2 --rebuild-bundled --format shared
cmp build/verified.koa2 data/ko-bundled.koa2
```

## 기존 로컬 사전과 출처

기존 로컬 사전은 표준국어대사전 XML [사본](https://github.com/spellcheck-ko/korean-dict-nikl/tree/42c0d01889f34536e9cf94fe57f62bd2055b1bde/stdict)의 로컬 추출본에서 선별했습니다. [원본 통계](source.json)는 추출 원본에 대한 기록입니다. [자료 정책](https://kdict.korean.go.kr/info/copyright)과 [CC BY-SA 2.0 KR](https://creativecommons.org/licenses/by-sa/2.0/kr/)을 참고하십시오. 동형어의 품사는 표기 단위로 합쳤습니다.

- `data/lexicon.tsv`는 표기 12,000개와 품사, 활용 예를, `data/guards.txt`는 충돌하는 다른 표기 598개를 담습니다. 이전 매핑(`c8a356a4`)은 자동 선택하지 않습니다. 두 파일이 있으면 `make PROFILE=local check`를 사용할 수 있습니다.
- [선별 도구](../tools/select.py)는 식별자, 표기, 품사, 활용 예의 네 열을 갖는 로컬 원본 TSV를 읽습니다. 선별에 쓰는 `conversation-core.txt`와 `conversation-extension.txt`는 기존 기본 규칙과 [KsponSpeech 재가공본](https://huggingface.co/datasets/PThi35/KsponSpeech/tree/e18ad79810ced5584143b138564adaec8b8f0f26/data)의 대화 빈도를 참고했습니다.
- 선택적 `tests/ranking.py`는 별도 `tests/wiki.tsv`가 필요합니다. [한국어 위키백과](https://ko.wikipedia.org/) 평가표에는 문서 80개의 ID, 분류, 어절과 기대 검색어가 있습니다. [기여자와 이용 조건](https://ko.wikipedia.org/wiki/위키백과:저작권)을 참고하십시오.

로컬 원본 TSV와 보호 목록, 대화 목록, 위키 평가표, 원본 자료, 결과 로그와 빌드는 Git 추적에서 제외합니다. 제3자 배포에 앞서 원자료별 이용 조건과 출처 고지, 재배포할 Redis 및 라이브러리의 조건을 별도로 검토해 주십시오.
