import os, secrets
try:  # load a local .env file if python-dotenv is installed (real env vars still win)
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=False)
except Exception:
    pass

def _list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]

class Settings:
    env = os.environ.get("APP_ENV", "development")
    database_url = os.environ.get("DATABASE_URL", "sqlite:///./data/centac.db")
    storage_dir = os.environ.get("STORAGE_DIR", "./data/files")
    secret_key = os.environ.get("SECRET_KEY", "")
    admin_email = os.environ.get("ADMIN_EMAIL", "")
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    # Origins allowed to call the chat API / embed the widget (CENTAC site)
    allowed_origins = _list("ALLOWED_ORIGINS", "https://www.centacpuducherry.in,https://centacpuducherry.in")
    # Crawler is hard-restricted to these hosts (SSRF protection)
    crawl_hosts = _list("CRAWL_HOSTS", "www.centacpuducherry.in,centacpuducherry.in")
    crawl_start_urls = _list(
        "CRAWL_START_URLS",
        "https://www.centacpuducherry.in/,https://www.centacpuducherry.in/admin/Ragav_admin/Open_report/display_info_web_archive,https://www.centacpuducherry.in/UgNeet_2026/,https://www.centacpuducherry.in/ugdegree_2026/"
    )
    crawl_max_pages = int(os.environ.get("CRAWL_MAX_PAGES", "5000"))
    # 0 means download every discovered document (not a small sample).
    crawl_max_docs = int(os.environ.get("CRAWL_MAX_DOCS", "0"))
    max_download_mb = int(os.environ.get("MAX_DOWNLOAD_MB", "50"))
    max_upload_mb = int(os.environ.get("MAX_UPLOAD_MB", "50"))
    sync_hour = int(os.environ.get("SYNC_HOUR", "2"))
    # LLM: LLM_PROVIDER = anthropic | openai | gemini | ollama | none.  openai = any OpenAI-compatible server
    # (OpenAI, Groq, OpenRouter, LM Studio, vLLM...) via LLM_BASE_URL.  Empty provider => auto-detect from key.
    llm_provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    llm_api_key = os.environ.get("LLM_API_KEY", "") or os.environ.get("ANTHROPIC_API_KEY", "")
    llm_model = os.environ.get("LLM_MODEL", "").strip()
    llm_base_url = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    llm_timeout = int(os.environ.get("LLM_TIMEOUT", "60"))
    rate_limit_per_min = int(os.environ.get("RATE_LIMIT_PER_MIN", "20"))
    min_confidence = float(os.environ.get("MIN_CONFIDENCE", "0.25"))
    ocr_min_conf = float(os.environ.get("OCR_MIN_CONF", "60"))
    trusted_proxy = os.environ.get("TRUSTED_PROXY", "false").lower() == "true"

    def validate(self):
        if self.env == "production":
            if len(self.secret_key) < 32:
                raise RuntimeError("SECRET_KEY must be >=32 chars in production")
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("Use PostgreSQL in production")
            if "*" in self.allowed_origins:
                raise RuntimeError("ALLOWED_ORIGINS must not contain * in production")
        elif not self.secret_key:
            self.secret_key = secrets.token_urlsafe(48)

settings = Settings()
