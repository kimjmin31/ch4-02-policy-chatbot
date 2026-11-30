# CH4 과제 2 — 임베딩을 이용한 사내 규정 챗봇

청킹 프리뷰, SHA-256 해시 기반 증분 인덱싱, 부서 필터·유사도 임계치 검색과 출처 표기 질의응답 API를 구현했습니다.

## 실행 방법

```bash
uv sync
cp .env.example .env    # OPENAI_API_KEY 입력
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

![청킹 프리뷰](docs/images/chunk-preview.png)

### 2. 증분 인덱싱 — 1차 호출과 2차 호출(스킵)

같은 요청을 두 번 보냅니다.

```bash
curl -X POST http://127.0.0.1:8000/v1/chatbot/documents/index -H "Content-Type: application/json" \
  -d '{"file_path": "data/hr_policy.txt", "doc_id": "hr_policy_2026", "department": "인사팀", "chunk_size": 500, "chunk_overlap": 50}'
```

1차 호출 — 신규 청크 적재

![증분 인덱싱 1차](docs/images/incremental-index-1.png)

2차 호출 — 해시가 같아 스킵

![증분 인덱싱 2차](docs/images/incremental-index-2.png)

### 3. 출처 표기 질의응답

```bash
curl -X POST http://127.0.0.1:8000/v1/chatbot/ask -H "Content-Type: application/json" \
  -d '{"question": "재택근무 코어타임은 몇 시부터 몇 시까지인가요?", "department": "인사팀", "top_k": 4, "score_threshold": 0.35}'
```

![출처 표기 질의응답](docs/images/ask-with-sources.png)
