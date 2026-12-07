from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr = SecretStr("")
    supabase_url: str = ""
    supabase_publishable_key: SecretStr = SecretStr("")
    repository_credentials_json: SecretStr = SecretStr("[]")
    app_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_llm_model: str = "qwen2.5-coder:3b"
    ollama_embed_model: str = "bge-m3"
    ollama_embed_dimensions: int = Field(default=1024, gt=0)
    ollama_num_ctx: int = Field(default=2048, gt=0)
    ollama_keep_alive: str = "30m"
    ollama_timeout_seconds: float = Field(default=120, gt=0)

    rag_file_bytes: int = Field(default=65536, gt=0)
    rag_repository_bytes: int = Field(default=2097152, gt=0)
    rag_chunk_lines: int = Field(default=24, gt=0)
    rag_chunk_overlap: int = Field(default=3, ge=0)
    rag_chunk_bytes: int = Field(default=640, ge=128)
    rag_embedding_batch: int = Field(default=4, ge=1, le=8)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_output_tokens: int = Field(default=320, ge=96)
    rag_min_similarity: float = Field(default=0.50, ge=-1, le=1)

    chat_context: int = Field(default=2048, ge=2048, le=8192)
    chat_output_tokens: int = Field(default=380, ge=160, le=900)
    impact_output_tokens: int = Field(default=128, ge=32, le=256)
    source_trace_depth: int = Field(default=3, ge=0, le=3)
    source_trace_symbols: int = Field(default=12, ge=1, le=16)
    source_trace_files: int = Field(default=7, ge=1, le=12)
    source_trace_scan_files: int = Field(default=32, ge=1, le=64)
    source_trace_windows: int = Field(default=16, ge=2, le=20)
    chat_top_k: int = Field(default=10, ge=2, le=20)
    chat_min_similarity: float = Field(default=0.47, ge=0, le=1)
    chat_timeout_seconds: float = Field(default=120, ge=10, le=150)
    inference_wait_seconds: float = Field(default=15, ge=1, le=60)

    index_work_dir: Path | None = None
    index_clone_bytes: int = Field(default=100 * 1024 * 1024, gt=0, le=120 * 1024 * 1024)
    index_source_bytes: int = Field(default=24 * 1024 * 1024, gt=0, le=64 * 1024 * 1024)
    index_file_bytes: int = Field(default=256 * 1024, gt=0, le=1024 * 1024)
    index_max_files: int = Field(default=500, gt=0, le=1000)
    index_max_chunks: int = Field(default=2000, gt=0, le=4000)
    index_chunk_lines: int = Field(default=60, gt=0, le=250)
    index_chunk_overlap: int = Field(default=10, ge=0)
    index_chunk_bytes: int = Field(default=1200, ge=128, le=4096)
    index_clone_timeout_seconds: int = Field(default=120, gt=0, le=300)
    index_extract_timeout_seconds: int = Field(default=45, gt=0, le=120)
    index_job_timeout_seconds: int = Field(default=1800, gt=0, le=3600)
    index_poll_seconds: float = Field(default=2, ge=0.5, le=10)

    @property
    def index_lease_seconds(self) -> int:
        return int(max(300, self.index_clone_timeout_seconds, self.index_extract_timeout_seconds,
                       self.ollama_timeout_seconds) + 60)

    @property
    def allowed_app_origins(self) -> list[str]:
        origins = [origin.strip() for origin in self.app_origins.split(",") if origin.strip()]
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"} or not parsed.hostname
                or "*" in origin or parsed.username is not None or parsed.path or parsed.query or parsed.fragment
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("APP_ORIGINS must contain explicit HTTP or HTTPS origins.")
        return origins
