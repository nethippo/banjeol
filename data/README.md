# 사전과 시험 자료

## 기본 사전

Redis Search 설치는 저장소에 포함된 [KOA2 shared 사전](ko-bundled.koa2)을 기본으로 사용합니다. [설치 안내](../README.md#koa2-다운로드)와 [영문 안내](../README.en.md#download-koa2)를 참고하십시오. [기본 규칙](rules.txt)은 기존 한국어 프로젝트의 `korean/core.txt` 및 `korean/rules.py`에서 분리했습니다. [기존 고지](COPYING)를 함께 보관합니다. [추가 표기](seed.tsv), [보호 표기](seed-guards.txt), [명사와 하다 연결 목록](pairs.txt)을 적용한 결과는 표제어 1,496개, 검색 키 8,183개입니다. 표제어와 활용형 검색 키는 개수가 다릅니다.

[컴파일러](../tools/compile_dict.py)는 복수 원형이 충돌하는 후보와 보호 항목을 걸러 냅니다. 생성기를 직접 실행할 때는 기본 형식이 `KOA1`이므로 `--format shared`를 지정해야 배포용 KOA2를 생성할 수 있습니다. [프로필](../profile.json)에서 생성 파일의 크기와 SHA-256을 확인할 수 있습니다. [일반 입력](../tests/raw-inputs.tsv)과 [업무 입력](../tests/domain-inputs.tsv)은 직접 작성한 회귀 자료 303개입니다.

기본 사전을 재생성하려면 저장소 루트에서 아래 명령을 실행합니다. 입력이 바뀌면 생성 결과와 `profile.json`의 기본 사전 크기, 논리 지문 및 SHA-256을 함께 검토하십시오. `make redis-check`는 파일이 프로필과 일치하지 않으면 실패합니다.

```sh
python3 -B tools/compile_dict.py data/ko-bundled.koa2 --format shared
make redis-check
```

## 로컬 확장 사전

확장 사전은 표준국어대사전 XML [사본](https://github.com/spellcheck-ko/korean-dict-nikl/tree/42c0d01889f34536e9cf94fe57f62bd2055b1bde/stdict)의 로컬 추출본에서 선별했습니다. [원본 통계](source.json)는 추출 원본에 대한 기록입니다. [자료 정책](https://kdict.korean.go.kr/info/copyright)과 [CC BY-SA 2.0 KR](https://creativecommons.org/licenses/by-sa/2.0/kr/)을 참고하십시오. 동형어의 품사는 표기 단위로 합쳤습니다.

- `data/lexicon.tsv`는 표기 12,000개와 품사, 활용 예를, `data/guards.txt`는 충돌하는 다른 표기 598개를 담습니다. 두 파일이 있으면 `make PROFILE=local check`를 사용할 수 있습니다.
- [선별 도구](../tools/select.py)는 식별자, 표기, 품사, 활용 예의 네 열을 갖는 로컬 원본 TSV를 읽습니다. 선별에 쓰는 `conversation-core.txt`와 `conversation-extension.txt`는 기존 기본 규칙과 [KsponSpeech 재가공본](https://huggingface.co/datasets/PThi35/KsponSpeech/tree/e18ad79810ced5584143b138564adaec8b8f0f26/data)의 대화 빈도를 참고했습니다.
- 선택적 `tests/ranking.py`는 별도 `tests/wiki.tsv`가 필요합니다. [한국어 위키백과](https://ko.wikipedia.org/) 평가표에는 문서 80개의 ID, 분류, 어절과 기대 검색어가 있습니다. [기여자와 이용 조건](https://ko.wikipedia.org/wiki/위키백과:저작권)을 참고하십시오.

확장 사전과 보호 목록, 대화 목록, 위키 평가표, 원본 자료, 결과 로그와 빌드는 Git 추적에서 제외합니다. 제3자 배포에 앞서 원자료별 이용 조건과 출처 고지, 재배포할 Redis 및 라이브러리의 조건을 별도로 검토해 주십시오.
