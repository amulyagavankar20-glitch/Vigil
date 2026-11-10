from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://safequery:safequery@localhost:5432/safequery"
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    cors_origins: str = "http://localhost:5173"
    seed_admin_email: str = "admin@safequery.dev"
    seed_admin_password: str = "admin123"
    seed_demo_users: bool = False  # creates analyst@/viewer@safequery.dev with demo passwords
    auto_create_tables: bool = True  # dev/test convenience; production runs `alembic upgrade head` instead
    log_level: str = "INFO"
    bcrypt_rounds: int = 12

    # Target DB: always connect with the read-only role.
    target_database_url: str = "postgresql+asyncpg://safequery_ro:safequery_ro@localhost:5432/safequery"
    target_schemas: str = "analytics"
    default_schema: str = "analytics"
    max_rows: int = 500
    statement_timeout_ms: int = 10_000

    # LLM (Groq, gpt-oss)
    groq_api_key: str = ""
    llm_provider: str = "groq"  # groq | oracle (offline demo: answers only the golden-set questions)
    llm_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.0

    # Agent loop
    hitl_mode: str = "always"  # always | risky | off
    hitl_risk_threshold: float = 0.4  # used when hitl_mode == "risky"
    max_repairs: int = 2
    insight_rows: int = 20
    insight_enabled: bool = True

    # Schema retrieval
    embeddings: str = "default"  # "default" = Chroma's bundled ONNX MiniLM, "hash" = offline/test
    chroma_dir: str = ""  # empty = ephemeral, rebuilt on startup
    schema_top_k: int = 6

    # Rate limiting (in-process, per worker; 0 disables a limit)
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = 60
    login_rate_limit: int = 10
    refresh_rate_limit: int = 60
    query_rate_limit: int = 30
    password_rate_limit: int = 5

    @property
    def target_schema_list(self) -> list[str]:
        return [s.strip() for s in self.target_schemas.split(",") if s.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
