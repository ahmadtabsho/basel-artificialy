"""Central configuration: paths, gateway credentials, thresholds.

Secrets are read from the environment or from a local `.env` file (never hard-coded).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


_load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.environ.get("DATA_DIR", "D:/hackapertus-artificialy"))
TRAIN_DIR = DATA_DIR / "train"
TEST_DIR = DATA_DIR / "test"
TRAIN_CSV = DATA_DIR / "train.csv"
SUBMISSION_TEMPLATE = DATA_DIR / "submission.csv"
SQLITE_PATH = DATA_DIR / "elsinore.sqlite"
SCHEMA_PATH = DATA_DIR / "extraction.schema.json"

CACHE_DIR = ROOT / "cache"
OCR_CACHE = CACHE_DIR / "ocr"          # stage 1 output, one JSON per document
LLM_CACHE = CACHE_DIR / "llm"          # Apertus responses, keyed by prompt hash
EXTRACT_CACHE = CACHE_DIR / "extract"  # stage 2 output
OUT_DIR = ROOT / "outputs"
for _d in (OCR_CACHE, LLM_CACHE, EXTRACT_CACHE, OUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Apertus via the Keera gateway (CSCS, Swiss-hosted, OpenAI-compatible) ---
KEERA_BASE_URL = os.environ.get("KEERA_BASE_URL", "https://gateway.keera.ch/api/v1")
KEERA_API_KEY = os.environ.get("KEERA_API_KEY", "")
MODEL_EXTRACT = os.environ.get("APERTUS_EXTRACT_MODEL", "apertus-v1-5-70b")
MODEL_AGENT = os.environ.get("APERTUS_AGENT_MODEL", "apertus-v1-5-70b")
MODEL_JUDGE = os.environ.get("APERTUS_JUDGE_MODEL", "apertus-v1-5-70b-thinking")

# --- The buyer: every legitimate invoice must be addressed to this company ---
BUYER_NAME = "Elsinore Research AG"
BUYER_STREET = "Austrasse"
BUYER_HOUSE = "39"
BUYER_ZIP = "4052"
BUYER_CITY = "Basel"
BUYER_UID = "CHE-030.006.295"

# --- Decision thresholds (stage 5 routing) ---
P_LOW = float(os.environ.get("P_LOW", 0.15))
P_HIGH = float(os.environ.get("P_HIGH", 0.85))
# Watch flags (audit.watch_flags): no rule, no model signal, so a person looks before money leaves.
# Amount: log10(total / vendor's median paid). 13 of 168 paid training invoices are over 10x (log 1), none
# over 66x, so the alarm sits at 100x (log 2) to stay quiet on normal invoices.
WATCH_AMOUNT_LOG10 = float(os.environ.get("WATCH_AMOUNT_LOG10", 2.0))
WATCH_MIN_OCR = float(os.environ.get("WATCH_MIN_OCR", 0.90))
# Out of distribution (elsinore/ood.py): TabPFN is "unsure" when this many features drift from its training rows.
OOD_MIN_DRIFT = int(os.environ.get("OOD_MIN_DRIFT", 2))
OOD_MARGIN = float(os.environ.get("OOD_MARGIN", 0.25))      # share of the training range allowed beyond it
OOD_MAX_NAN = float(os.environ.get("OOD_MAX_NAN", 0.0))     # an empty value drifts if training is empty this rarely
# A vendor without a Swiss UID but with a valid foreign VAT number: count that number as the tax id (off = the
# challenge's rule, where a missing UID is a missing mandatory field).
ACCEPT_FOREIGN_VAT_ID = os.environ.get("ACCEPT_FOREIGN_VAT_ID", "0") == "1"
