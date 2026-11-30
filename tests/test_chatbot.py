import re
from fastapi.testclient import TestClient
from langchain_core.documents import Document
import main
from chatbot import generator, indexer
from chatbot.chunker import preview_chunking, split_and_enrich
from chatbot.schemas import CitedAnswerOutput
from tests.conftest import FakeStructuredLLM


# 1. 청킹 프리뷰
def test_preview_compares_small_and_large_chunks(policy_files):
    result = preview_chunking("data/hr_policy.txt", small_size=60, large_size=500, overlap=50)

    assert result["small_strategy"]["count"] > result["large_strategy"]["count"] == 1
    assert result["small_strategy"]["sample"].startswith("제1조(연차휴가)")


def test_preview_endpoint_and_missing_file(policy_files):
    client = TestClient(main.app)  # with 없이 생성 → lifespan(DB 연결) 실행 안 함

    ok = client.post("/v1/chatbot/chunks/preview", json={"file_path": "data/hr_policy.txt", "small_chunk_size": 60})
    missing = client.post("/v1/chatbot/chunks/preview", json={"file_path": "data/없는파일.txt"})
    invalid = client.post("/v1/chatbot/chunks/preview", json={"small_chunk_size": 10})

    assert ok.status_code == 200 and ok.json()["data"]["small_strategy"]["chunk_size"] == 60
    assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"
    assert invalid.status_code == 422 and invalid.json()["code"] == "REQUEST_VALIDATION_ERROR"


# 2. 메타데이터 + SHA-256 + 증분 인덱싱
def test_split_and_enrich_adds_policy_metadata(policy_files):
    chunks = split_and_enrich("data/security_guide.txt", "security_2026", "정보보안팀", chunk_size=100, chunk_overlap=0)

    assert len(chunks) == 2
    meta = chunks[0].metadata
    assert set(meta) == {"doc_id", "department", "page", "chunk_index", "content_hash"}
    assert meta["department"] == "정보보안팀" and meta["chunk_index"] == 0
    assert re.fullmatch(r"[0-9a-f]{64}", meta["content_hash"])


class FakeStore:
    def __init__(self):
        self.added = []

    def add_documents(self, docs, ids):
        self.added.append(list(ids))


def test_index_skips_chunks_whose_hash_already_exists(policy_files, monkeypatch):
    store = FakeStore()
    saved_hashes: set[str] = set()
    monkeypatch.setattr(indexer, "get_vector_store", lambda name: store)
    monkeypatch.setattr(indexer, "_fetch_existing_hashes", lambda doc_id: set(saved_hashes))

    first = indexer.index_policy_document("data/hr_policy.txt", "hr_policy_2026", "인사팀", chunk_size=60, chunk_overlap=0)
    # 1차 적재로 DB에 해시가 저장된 상황을 만듭니다.
    saved_hashes.update(c.metadata["content_hash"] for c in split_and_enrich("data/hr_policy.txt", "hr_policy_2026", "인사팀", 60, 0))
    second = indexer.index_policy_document("data/hr_policy.txt", "hr_policy_2026", "인사팀", chunk_size=60, chunk_overlap=0)

    assert first["inserted_chunks"] == first["total_chunks"] > 1 and first["skipped_chunks"] == 0
    assert second["inserted_chunks"] == 0 and second["skipped_chunks"] == first["total_chunks"]
    assert len(store.added) == 1  # 2차 호출은 임베딩·적재를 하지 않음
    assert store.added[0][0].startswith("hr_policy_2026_0_")


# 3. 출처 표기 질의응답
DOCS = [
    Document(page_content="제2조(재택근무) 코어타임은 10:00~16:00이다.", metadata={"doc_id": "hr_policy_2026", "department": "인사팀", "page": 1}),
    Document(page_content="제1조(연차휴가) 1개월 개근 시 1일의 유급휴가", metadata={"doc_id": "hr_policy_2026", "department": "인사팀", "page": 1}),
]


def test_ask_maps_only_valid_cited_numbers(monkeypatch):
    llm = FakeStructuredLLM(CitedAnswerOutput(answer="코어타임은 10:00~16:00입니다.[1]", cited_numbers=[1, 5]))
    monkeypatch.setattr(generator, "retrieve_policy_chunks", lambda *args: DOCS)
    monkeypatch.setattr(generator, "get_llm", lambda: llm)

    result = generator.ask_policy_chatbot("재택근무 코어타임은?", "인사팀", 4, 0.35)

    assert result["answer"].endswith("[1]")
    assert result["citations"] == [{"ref_number": 1, "doc_id": "hr_policy_2026", "department": "인사팀", "page": 1}]
    assert result["retrieved_count"] == 2
    system_prompt = llm.calls[0][0].content
    assert "[1] 문서ID: hr_policy_2026 | 부서: 인사팀" in system_prompt


def test_ask_without_docs_skips_llm(monkeypatch):
    llm = FakeStructuredLLM(None)
    monkeypatch.setattr(generator, "retrieve_policy_chunks", lambda *args: [])
    monkeypatch.setattr(generator, "get_llm", lambda: llm)

    result = generator.ask_policy_chatbot("점심 메뉴 추천", None, 4, 0.35)

    assert result["answer"] == "제공된 사내 규정에서 관련 내용을 찾을 수 없습니다."
    assert result["citations"] == [] and llm.calls == []


def test_ask_endpoint_validation():
    client = TestClient(main.app)

    res = client.post("/v1/chatbot/ask", json={"question": "연차", "top_k": 50, "score_threshold": 2})

    body = res.json()
    assert res.status_code == 422
    assert set(body["errors"]) == {"top_k", "score_threshold"}
