"""Paths and settings of a run, read from the environment (and `.env`, which Git ignores)."""

import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv

REPOSITORY_DIR = Path(__file__).resolve().parents[2]
load_dotenv(REPOSITORY_DIR / ".env")

DATA_DIR = Path(os.environ.get("DATA_DIR", REPOSITORY_DIR / "data"))
DATABASE_PATH = DATA_DIR / "elsinore.sqlite"
TRAIN_LABELS_PATH = DATA_DIR / "train.csv"
CACHE_DIR = Path(os.environ.get("CACHE_DIR", REPOSITORY_DIR / "cache"))
EXPERIMENT_LOG_PATH = REPOSITORY_DIR / "experiments" / "log.jsonl"

LLM_NAME = os.environ.get("LLM_NAME", "apertus-v1-5-70b")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://gateway.keera.ch/api/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")

RANDOM_SEED = 0


def git_commit() -> str:
    """The short id of the checked-out commit, for the experiment log."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=REPOSITORY_DIR,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
