"""Application configuration loaded from .env, environment variables, or Streamlit secrets."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

# Always load project-folder .env reliably even if started from another working directory
load_dotenv(dotenv_path=ENV_PATH, override=False)

APP_NAME = "PGmate AI"
APP_TAGLINE = "Intelligent Property & PG Management"
APP_VERSION = "1.0.0"


def reload_env() -> None:
    """Reload local .env into the current process (used after saving Settings)."""
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)


def _get_setting(key: str, default: str = "") -> str:
    """Read a setting from env vars (re-reading .env if unset) or Streamlit secrets."""
    env_val = os.getenv(key)
    if env_val is not None and env_val.strip():
        return env_val.strip()
    try:
        import streamlit as st

        if key in st.secrets:
            secret_val = str(st.secrets[key]).strip()
            if secret_val:
                return secret_val
    except Exception:
        pass
    return default


def get_currency_symbol() -> str:
    return _get_setting("CURRENCY_SYMBOL", "₹")


def get_llm_provider() -> str:
    return _get_setting("LLM_PROVIDER", "gemini").lower()


def get_llm_model() -> str:
    return _get_setting("LLM_MODEL", "gemini-3.5-flash")


def get_llm_api_key() -> str:
    """Return the configured LLM API key, or an empty string if unset/placeholder."""
    key = _get_setting("LLM_API_KEY", "")
    if not key or key.lower() in {"your_api_key_here", "your-real-key-here", "changeme", "none"}:
        return ""
    return key


def has_llm_api_key() -> bool:
    """Return True if a non-placeholder LLM API key is configured."""
    return bool(get_llm_api_key())


def save_env_values(updates: dict[str, str]) -> None:
    """Safely update or append key=value entries in the project .env file and reload env."""
    lines: list[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

    remaining = {k: str(v).strip() for k, v in updates.items()}
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    reload_env()


# Module-level convenience constants (kept for backward compatibility)
CURRENCY_SYMBOL = get_currency_symbol()
LLM_PROVIDER = get_llm_provider()
LLM_MODEL = get_llm_model()

_raw_db_path = _get_setting("DATABASE_PATH", "data/pgmate.db")
DATABASE_PATH = (
    Path(_raw_db_path)
    if Path(_raw_db_path).is_absolute()
    else (BASE_DIR / _raw_db_path)
)
