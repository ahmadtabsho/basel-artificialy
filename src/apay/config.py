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


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(os.environ.get("APAY_DATA_DIR", ROOT / "data"))
    artifacts_dir: Path = Path(os.environ.get("APAY_ARTIFACTS_DIR", ROOT / "artifacts"))
    render_dpi: int = int(os.environ.get("APAY_RENDER_DPI", "200"))
    ocr_backend: str = os.environ.get("APAY_OCR_BACKEND", "textlayer")

    # Apertus, behind an OpenAI-compatible endpoint (CSCS gateway, or our own vLLM server).
    llm_name: str = os.environ.get("LLM_NAME", "swiss-ai/Apertus-v1.5-8B")
    llm_base_url: str = os.environ.get("LLM_BASE_URL", "http://localhost:8000/v1")
    llm_api_key: str = field(default=os.environ.get("LLM_API_KEY", "EMPTY"), repr=False)
    llm_seed: int = 0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "elsinore.sqlite"

    def split_dir(self, split: str) -> Path:
        return self.data_dir / split


def settings() -> Settings:
    return Settings()
