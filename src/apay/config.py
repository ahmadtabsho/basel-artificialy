"""Paths, runtime detection and model settings, in one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def detect_runtime() -> str:
    """Where we run: `hf` (Hugging Face Spaces/Jobs), `colab`, `kaggle` or `local`."""
    if os.environ.get("SPACE_ID") or os.environ.get("HF_JOB_ID"):
        return "hf"
    if os.environ.get("COLAB_RELEASE_TAG"):
        return "colab"
    if os.environ.get("KAGGLE_KERNEL_RUN_TYPE"):
        return "kaggle"
    return "local"


def _env(name: str, default: str):
    """Read the environment when Settings() is created, not at import: a notebook can change it."""
    return field(default_factory=lambda: os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("APAY_DATA_DIR", ROOT / "data")))
    artifacts_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("APAY_ARTIFACTS_DIR", ROOT / "artifacts")))
    render_dpi: int = field(default_factory=lambda: int(os.environ.get("APAY_RENDER_DPI", "200")))
    ocr_backend: str = _env("APAY_OCR_BACKEND", "docling")

    # Apertus, behind an OpenAI-compatible endpoint (Keera gateway, or our own vLLM server).
    llm_name: str = _env("LLM_NAME", "apertus-v1-5-70b")
    llm_base_url: str = _env("LLM_BASE_URL", "https://gateway.keera.ch/api/v1")
    llm_api_key: str = field(default_factory=lambda: os.environ.get("LLM_API_KEY", ""), repr=False)
    llm_seed: int = 0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "elsinore.sqlite"

    def split_dir(self, split: str) -> Path:
        return self.data_dir / split


def settings() -> Settings:
    return Settings()
