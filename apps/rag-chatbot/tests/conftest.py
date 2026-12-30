import os
import sys
import tempfile

# Make `from main import app` and `import rag` work when pytest runs from app/.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TMP = tempfile.mkdtemp(prefix="ailab-data-")

# Configure the environment BEFORE importing the app/rag modules.
os.environ.setdefault("CHATBOT_WEBHOOK_SECRET", "chatbot-secret")
os.environ.setdefault("TEAMS_WEBHOOK_SECRET", "teams-secret")
os.environ["OPENAI_API_KEY"] = os.environ.get("OPENAI_API_KEY", "test-key")  # llm_enabled for tests
os.environ["DATA_DIR"] = _TMP
os.environ["RAG_INGEST_MODE"] = "deterministic"
os.environ["DOCUMENTS_BUCKET_NAME"] = "ai-lab-documents-test"
os.environ.pop("DOCUMENTS_QUEUE_URL", None)

import pytest  # noqa: E402

from rag import providers, store  # noqa: E402
from rag.config import settings  # noqa: E402

from fakes import FakeProvider  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_store(tmp_path, monkeypatch):
    """Every test gets a clean registry + vector store."""
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "sqs_queue_url", "")
    store.reset_store()
    providers.set_provider(None)
    yield
    store.reset_store()
    providers.set_provider(None)


@pytest.fixture()
def fake_provider(monkeypatch):
    """Install a scripted offline provider and return a factory."""

    def _make(chat_script=None):
        provider = FakeProvider(chat_script or [])
        monkeypatch.setattr(providers, "get_provider", lambda: provider)
        return provider

    return _make
