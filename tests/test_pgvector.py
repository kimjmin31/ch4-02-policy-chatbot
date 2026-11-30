"""실제 PostgreSQL + pgvector로 증분 인덱싱과 부서 필터를 확인합니다.

OpenAI 키 없이 돌도록 가짜 임베딩을 쓰고, 테스트 전용 컬렉션을 만든 뒤 마지막에 삭제합니다.
DB에 연결할 수 없으면 건너뜁니다.
"""
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from chatbot import indexer, retriever
from shared.core import vector_store
from shared.core.config import settings
from tests.conftest import requires_db

pytestmark = requires_db
TEST_COLLECTION = "test_company_policies"


@pytest.fixture
def fake_pg(monkeypatch, policy_files):
    monkeypatch.setattr(vector_store, "get_embeddings", lambda: DeterministicFakeEmbedding(size=1536))
    monkeypatch.setattr(settings, "CHATBOT_COLLECTION", TEST_COLLECTION)
    yield
    vector_store.get_vector_store(TEST_COLLECTION).delete_collection()


def test_second_index_skips_all_chunks(fake_pg):
    first = indexer.index_policy_document("data/hr_policy.txt", "hr_policy_2026", "인사팀", 60, 0)
    second = indexer.index_policy_document("data/hr_policy.txt", "hr_policy_2026", "인사팀", 60, 0)

    assert first["inserted_chunks"] == first["total_chunks"] > 0
    assert second["inserted_chunks"] == 0 and second["skipped_chunks"] == second["total_chunks"]
    assert indexer._fetch_existing_hashes("hr_policy_2026")


# 가짜 임베딩은 무작위 벡터라 관련도가 음수로 나올 수 있어 LangChain이 경고를 냅니다. (실제 임베딩에서는 해당 없음)
@pytest.mark.filterwarnings("ignore:Relevance scores must be between 0 and 1")
def test_retriever_applies_department_filter(fake_pg):
    indexer.index_policy_document("data/hr_policy.txt", "hr_policy_2026", "인사팀", 60, 0)
    indexer.index_policy_document("data/security_guide.txt", "security_2026", "정보보안팀", 60, 0)

    docs = retriever.retrieve_policy_chunks("VPN 접속 오류", department="정보보안팀", top_k=4, score_threshold=0.0)

    assert docs and all(d.metadata["department"] == "정보보안팀" for d in docs)
