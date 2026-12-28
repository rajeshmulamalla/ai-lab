import os
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv"}


@dataclass
class Settings:
    # AWS
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    documents_bucket: str = os.getenv("DOCUMENTS_BUCKET_NAME", "")
    sqs_queue_url: str = os.getenv("DOCUMENTS_QUEUE_URL", "")
    raw_prefix: str = "raw/"

    # LLM provider (OpenAI-compatible: OpenAI, Groq, Gemini-compat, Ollama, ...)
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
    rag_model: str = os.getenv("RAG_MODEL") or "gpt-4o-mini"
    embed_model: str = os.getenv("EMBED_MODEL") or "text-embedding-3-small"

    # Local persistence (Chroma + SQLite registry)
    data_dir: Path = Path(os.getenv("DATA_DIR", "./data"))

    # Webhooks / API auth
    chatbot_webhook_secret: str = os.getenv("CHATBOT_WEBHOOK_SECRET", "")
    teams_webhook_secret: str = os.getenv("TEAMS_WEBHOOK_SECRET", "")
    cors_origins: str = os.getenv("CORS_ORIGINS", "")

    # Uploads
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "10"))

    # Agents
    max_iterations: int = int(os.getenv("RAG_MAX_ITERATIONS", "4"))
    top_k: int = int(os.getenv("RAG_TOP_K", "5"))
    ingest_mode: str = os.getenv("RAG_INGEST_MODE") or "agent"  # "agent" | "deterministic"
    temperature: float = 0.2

    # Chunking
    chunk_target_words: int = int(os.getenv("CHUNK_TARGET_WORDS", "500"))
    chunk_overlap_words: int = int(os.getenv("CHUNK_OVERLAP_WORDS", "75"))

    # Embedding batch size (OpenAI accepts up to 64-100 inputs per call)
    embed_batch_size: int = 64

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key)


settings = Settings()
