import pytest
from langchain_core.runnables import RunnableLambda
from sqlalchemy import create_engine, text
from shared.core.config import settings


class FakeStructuredLLM:
    """with_structured_output()이 미리 정한 답을 돌려주는 테스트용 LLM"""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def with_structured_output(self, schema):
        def respond(prompt_value):
            self.calls.append(prompt_value.to_messages())
            return self.answer
        return RunnableLambda(respond)


def db_available() -> bool:
    try:
        engine = create_engine(settings.DATABASE_URL, connect_args={"connect_timeout": 3})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


requires_db = pytest.mark.skipif(not db_available(), reason="PostgreSQL에 연결할 수 없습니다.")


@pytest.fixture
def policy_files(tmp_path, monkeypatch):
    """실습과 같은 샘플 규정 파일을 임시 폴더의 data/에 만듭니다."""
    import main
    monkeypatch.chdir(tmp_path)
    main._prepare_sample_data()
    return tmp_path / "data"
