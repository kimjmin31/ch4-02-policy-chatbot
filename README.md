# CH4 과제 2 — 임베딩을 이용한 사내 규정 챗봇

과제 1 공통 인프라 위에 사내 규정 챗봇 API를 만들었습니다.
`[실습 1] 임베딩을 이용한 사내 규정 챗봇 시스템` 실습 코드([rag-enterprise-api](https://github.com/yonggyo1125/rag_practice/tree/main/rag-enterprise-api))를 기준으로 작성했습니다.

| API | 하는 일 |
|---|---|
| `POST /v1/chatbot/chunks/preview` | `RecursiveCharacterTextSplitter`로 작은/큰 청크 크기의 분할 결과를 비교 |
| `POST /v1/chatbot/documents/index` | `PolicyMetadata`와 SHA-256 해시를 만들고, DB의 해시와 대조(`_fetch_existing_hashes`)해 신규·수정 청크만 적재 |
| `POST /v1/chatbot/ask` | 부서 Pre-filtering(`department`)과 `score_threshold`를 적용한 Retriever로 검색하고, `with_structured_output(CitedAnswerOutput)`으로 인용 번호와 출처를 매핑 |

## 프로젝트 구조

```
ch4-02-policy-chatbot/
├── src/
│   ├── main.py                 # lifespan(샘플 규정 생성 + company_policies 초기화), 라우터 등록
│   ├── chatbot/
│   │   ├── schemas.py          # PolicyMetadata, 요청 DTO, CitedAnswerOutput
│   │   ├── chunker.py          # 문서 로딩(Text/PDF), 청킹 비교, 메타데이터·SHA-256 부여
│   │   ├── indexer.py          # _fetch_existing_hashes + 증분 적재
│   │   ├── retriever.py        # similarity_score_threshold + {"department": {"$eq": ...}} 필터
│   │   ├── generator.py        # [n] 번호 문맥 → 구조화 출력 → 인용 번호를 출처 메타데이터로 매핑
│   │   └── router.py           # /v1/chatbot/...
│   └── shared/core/            # 과제 1 공통 인프라
└── tests/                      # pytest 9개 (실제 PGVector 증분 인덱싱 포함)
```

## 핵심 설계

- **청킹**: `separators=["\n\n", "\n", ". ", " ", ""]`로 조항(문단) 단위를 먼저 지키며 자릅니다.
- **증분 인덱싱**: 청크 본문의 SHA-256을 `content_hash`로 저장하고, 같은 `doc_id`의 기존 해시와 비교해 새 해시만 임베딩합니다. 청크 ID는 `{doc_id}_{chunk_index}_{해시 앞 8자리}`입니다.
- **검색**: `as_retriever(search_type="similarity_score_threshold", search_kwargs={"k", "score_threshold", "filter"})`. 임계치 미만의 무관한 청크는 LLM에 넘기지 않습니다.
- **출처 표기**: 문맥에 `[1] 문서ID | 부서 | 페이지`를 붙여 넘기고, LLM이 `cited_numbers`로 밝힌 번호 중 실제 검색 범위(1~검색 수) 안의 번호만 출처로 돌려줍니다.

## 실습 코드와 다른 점

| 위치 | 변경 | 이유 |
|---|---|---|
| `chatbot/indexer.py` | `get_raw_pg_connection()` → `get_raw_db_connection()` | 실습 코드는 정의되지 않은 함수를 호출하고, 그 오류를 `except`가 삼켜 **기존 해시 조회가 항상 비어 있었습니다.** 그래서 2차 인덱싱에서도 스킵되지 않았습니다. 수정 후 2차 호출에서 전부 스킵되는 것을 실제 DB 테스트로 확인했습니다. |
| `shared/core/exception_handlers.py` | 422 상수 이름 변경 | starlette 1.10 대응 (과제 1과 같음) |
| `main.py` | `GET /health` 추가, 이 과제에 필요한 `company_policies` 컬렉션만 초기화 | 과제별 저장소로 나눴기 때문 |

`chatbot/chunker.py`가 쓰는 `langchain_community` 로더는 "지원 종료 예정" 경고를 냅니다. 현재 동작에는 문제가 없어 실습 코드를 그대로 두었습니다.

## 실행 방법

```bash
uv sync
cp .env.example .env          # OPENAI_API_KEY 입력
docker run -d --name postgres -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=postgres -p 5432:5432 pgvector/pgvector:pg17
uv run uvicorn main:app --app-dir src --reload
```

## 실행 결과

### 1. 청킹 프리뷰

```bash
curl -X POST http://127.0.0.1:8000/v1/chatbot/chunks/preview -H "Content-Type: application/json" \
  -d '{"file_path": "data/hr_policy.txt", "small_chunk_size": 100, "large_chunk_size": 500, "chunk_overlap": 50}'
```

```json
"data": {
  "small_strategy": {"chunk_size": 100, "count": 2, "sample": "제1조(연차휴가) 입사 1년 미만 근로자는 1개월 개근 시 1일의 유급휴가가 발생한다."},
  "large_strategy": {"chunk_size": 500, "count": 1, "sample": "제1조(연차휴가) ... \n\n제2조(재택근무) 주 2회까지 팀장 승인 하에 원격 근무를 신청할 수 있으며, 코어타임은 10:00~16:00이다."}
}
```

![청킹 프리뷰](docs/images/chunk-preview.png)

### 2. 증분 인덱싱 — 1차 호출과 2차 호출(스킵)

```bash
curl -X POST http://127.0.0.1:8000/v1/chatbot/documents/index -H "Content-Type: application/json" \
  -d '{"file_path": "data/hr_policy.txt", "doc_id": "hr_policy_2026", "department": "인사팀", "chunk_size": 500, "chunk_overlap": 50}'
```

> 실제 OpenAI 키로 두 번 호출한 화면을 넣습니다. 1차는 `inserted_chunks`가 전체 청크 수, 2차는 `inserted_chunks: 0`, `skipped_chunks`가 전체 청크 수입니다. 1차에는 서버 로그에 `[hr_policy_2026] 신규 청크 N건 적재 완료 (스킵: 0건)`이 찍히고, 2차에는 적재가 없어 이 로그가 찍히지 않습니다.

![증분 인덱싱](docs/images/incremental-index.png)

### 3. 부서 필터 + 출처 표기 질의응답

```bash
curl -X POST http://127.0.0.1:8000/v1/chatbot/ask -H "Content-Type: application/json" \
  -d '{"question": "재택근무 코어타임은 몇 시부터 몇 시까지인가요?", "department": "인사팀", "top_k": 4, "score_threshold": 0.35}'
```

> 실제 OpenAI 키로 실행한 화면을 넣습니다. `answer` 문장 끝에 `[1]` 같은 인용 번호가, `citations`에 번호별 `doc_id`·`department`·`page`가 들어갑니다.

![출처 표기 질의응답](docs/images/ask-with-sources.png)

## 테스트

```bash
uv run pytest -v
```

9개 테스트: 청킹 비교, 404·422 응답, `PolicyMetadata`·SHA-256, 해시가 같으면 스킵, 유효한 인용 번호만 출처로 매핑, 근거 없음 처리.
실제 PostgreSQL 테스트 2개(2차 인덱싱 전부 스킵, 부서 필터)는 가짜 임베딩으로 테스트 전용 컬렉션을 만들었다가 지우며, DB에 연결할 수 없으면 건너뜁니다.
