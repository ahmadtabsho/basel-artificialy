from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    """Application configuration loaded from environment and repository layout."""

    repo_root: Path
    data_dir: Path
    cache_dir: Path
    db_path: Path
    llm_name: str
    llm_base_url: str
    llm_api_key: str


def load_settings() -> Settings:
    """Load settings from `.env` and resolve data/cache paths."""
    repo_root = Path(__file__).resolve().parent.parent
    load_dotenv(repo_root / ".env")

    data_dir = repo_root / "data"
    if not data_dir.exists():
        fallback = repo_root.parent / "kaggle" / "hackapertus-artificialy"
        if fallback.exists():
            data_dir = fallback

    return Settings(
        repo_root=repo_root,
        data_dir=data_dir,
        cache_dir=repo_root / "cache" / "ocr_latin",
        db_path=data_dir / "elsinore.sqlite",
        llm_name=os.environ.get("LLM_NAME", "apertus-v1-5-70b"),
        llm_base_url=os.environ.get("LLM_BASE_URL", "https://gateway.keera.ch/api/v1"),
        llm_api_key=os.environ.get("LLM_API_KEY", ""),
    )
