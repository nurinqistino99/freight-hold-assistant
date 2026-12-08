"""Settings for the whole project.

Every other file does `from config import settings` instead of reading .env itself.
That way there is ONE place that knows where files are and what the secrets are.
"""
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from .env into os.environ (tiny version of python-dotenv)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        # A real environment variable wins over the .env file.
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(PROJECT_DIR / ".env")


class Settings:
    legacy_dir = Path(os.getenv("LEGACY_DIR", "../legacy-system"))
    exports_dir = legacy_dir / "exports"
    company_dir = legacy_dir / "company_files"

    # Our own working data (cleaned tables, vault, index). Ignored by git.
    data_dir = PROJECT_DIR / "data"

    llm_api_key = os.getenv("LLM_API_KEY", "")
    llm_model = os.getenv("LLM_MODEL", "")
    embedding_model = os.getenv("EMBEDDING_MODEL", "")

    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_api_base = os.getenv("TELEGRAM_API_BASE", "http://127.0.0.1:8082")

    smtp_host = os.getenv("SMTP_HOST", "127.0.0.1")
    smtp_port = int(os.getenv("SMTP_PORT", "1026"))
    review_reminder_minutes = int(os.getenv("REVIEW_REMINDER_MINUTES", "120"))

    app_secret_key = os.getenv("APP_SECRET_KEY", "")


settings = Settings()