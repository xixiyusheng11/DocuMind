from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DocuMind"
    environment: str = "dev"
    debug: bool = True
    api_prefix: str = "/api/v1"
    # Domestic embedding/chat APIs are faster without a local proxy.
    use_system_proxy: bool = False
    worker_metrics_port: int = 9100

    database_url: str = "postgresql+asyncpg://documind:documind@localhost:5432/documind"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_chat_model: str = "deepseek-chat"

    embedding_api_key: str = ""
    embedding_base_url: str = "https://api.siliconflow.cn/v1"
    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = 1024
    rerank_model: str = "BAAI/bge-reranker-v2-m3"

    upload_dir: str = "uploads"
    max_upload_bytes: int = 20 * 1024 * 1024
    chunk_size: int = 800
    chunk_overlap: int = 120
    embedding_batch_size: int = 32

    retrieval_candidates: int = 24
    retrieval_top_k: int = 8
    rrf_k: int = 60
    rerank_enabled: bool = True
    rerank_candidates: int = 20

    chat_history_limit: int = 10
    chat_max_context_chars: int = 6000
    deepseek_timeout_seconds: int = 120
    abstain_when_no_context: bool = True

    rate_limit_enabled: bool = True
    chat_rate_limit_per_minute: int = 20
    search_rate_limit_per_minute: int = 60
    upload_rate_limit_per_hour: int = 60
    retrieval_cache_ttl_seconds: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
