from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    github_api_base_url: str = "https://api.github.com"
    github_raw_base_url: str = "https://raw.githubusercontent.com"
    github_token: str | None = None
    github_user_agent: str = "RepoMind-AI/0.1.0"
    github_timeout_seconds: float = 20.0
    github_tree_timeout_seconds: float = 30.0

    max_file_size_bytes: int = 500 * 1024
    max_total_size_bytes: int = 5 * 1024 * 1024
    max_files: int = 30
    max_concurrent_requests: int = 8
    max_skipped_samples: int = 50

    # Stage 3: Code intelligence settings
    parser_timeout_ms: int = 2000
    parser_max_source_bytes: int = 500 * 1024
    parser_max_snippet_chars: int = 1000

    # Stage 4: Searchable knowledge & RAG settings
    knowledge_db_path: str = "repomind_knowledge.db"
    # Stage 6.9: Neon PostgreSQL connection (pooled URL for app, direct URL for migrations)
    database_url: str | None = None
    direct_url: str | None = None
    db_pool_min_size: int = 1
    db_pool_max_size: int = 4
    chunk_max_chars: int = 1800
    chunk_overlap_lines: int = 4

    embedding_provider: str = "gemini"
    embedding_model: str = "gemini-embedding-001"
    embedding_batch_size: int = 16
    embedding_timeout_seconds: float = 30.0
    embedding_max_retries: int = 3
    embedding_retry_max_wait_seconds: float = 65.0
    embedding_min_batch_interval_seconds: float = 1.0

    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: float = 45.0
    gemini_api_key: str | None = None

    retrieval_default_top_k: int = 5
    retrieval_max_top_k: int = 20
    retrieval_min_score: float = 0.0

    # Stage 5: Advanced repository intelligence settings
    retrieval_expand_dependencies: bool = False
    retrieval_symbol_aware: bool = False
    retrieval_expand_context: bool = False
    retrieval_max_dependency_hops: int = 1
    retrieval_max_expanded_chunks: int = 4
    retrieval_dependency_score_decay: float = 0.75
    retrieval_symbol_match_boost: float = 0.15
    retrieval_max_context_chars: int = 12000

    # Stage 6.4: CORS configuration (explicit origins only)
    cors_allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Stage 6.5: In-memory API rate limiting (per-process, single-worker)
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = 60
    rate_limit_index_per_minute: int = 3
    rate_limit_ask_per_minute: int = 10
    rate_limit_search_per_minute: int = 20
    rate_limit_analyze_per_minute: int = 5
    rate_limit_structure_per_minute: int = 5
    trust_proxy_headers: bool = False
    trusted_proxy_ips: list[str] = ["127.0.0.1", "::1"]

    # Stage 6.6: SQLite reliability & storage protection
    sqlite_busy_timeout_ms: int = 5000
    max_indexed_snapshots: int = 25
    # Stage 6.8: Lightweight snapshot retention policy (0 disables auto-expiry)
    snapshot_retention_days: int = 0


@lru_cache
def get_settings() -> Settings:
    return Settings()
