"""One command for the final test: PDFs (and the id template) in, a checked submission CSV out.

    .venv/bin/python -m src.final_run --pdfs /path/to/final_pdfs --template /path/to/submission.csv \
        --out submissions/final.csv

Runs exactly the pipeline of our best submission (v14: 2-shot Apertus extraction, IBAN/UID re-read,
deterministic decision, grounded clean-up with the second OCR read). Every step is cached, so a
rerun after an interruption continues where it stopped and makes no repeated Apertus calls.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FLAGS = ["--limit", "0", "--shots", "2", "--reread-ids", "--polish"]
EXAMPLE_FILES = 40  # cache/ocr_latin/train must hold exactly these 40 files: they fix the few-shot prompts


def fail(msg: str) -> None:
    print(f"\nSTOP: {msg}", flush=True)
    sys.exit(1)


def preflight(split: str) -> None:
    from src.config import load_settings
    from src.document_reader import _gpu_available

    s = load_settings()
    if not s.llm_api_key:
        fail("LLM_API_KEY is empty: copy .env.example to .env and set the gateway key.")
    n = len(list((ROOT / "cache" / "ocr_latin" / "train").glob("*.json")))
    if n != EXAMPLE_FILES:
        fail(f"cache/ocr_latin/train holds {n} files, not {EXAMPLE_FILES}. The few-shot examples would change "
             "and the run would no longer be the submission we validated. Restore the 40 files first.")
    print(f"  key set · few-shot cache OK ({n} files) · OCR on the {'GPU' if _gpu_available() else 'CPU (slow)'}",
          flush=True)
    if split in ("train",):
        fail("use another split name for the final PDFs; train is reserved for the labelled set")


def stage_pdfs(src: Path, split: str) -> list[str]:
    dst = ROOT / "data" / split
    dst.mkdir(parents=True, exist_ok=True)
    ids = []
    for pdf in sorted(src.glob("*.pdf")):
        target = dst / pdf.name
        if target.resolve() != pdf.resolve() and not target.exists():
            shutil.copy2(pdf, target)
        ids.append(pdf.stem)
    if not ids:
        fail(f"no PDFs in {src}")
    return ids


def run_pipeline(split: str, out: Path, log: Path) -> None:
    cmd = [sys.executable, "-m", "src.pipeline", "--split", split, *FLAGS, "--output", str(out)]
    with log.open("a") as fh:
        fh.write(f"\n$ {' '.join(cmd)}\n")
        fh.flush()
        code = subprocess.call(cmd, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
    if code != 0:
        print(f"  pipeline exited with {code}; see {log}", flush=True)


def check(df: pd.DataFrame, ids: list[str]) -> list[str]:
    """Problems that would make the file wrong; empty when it is ready to submit."""
    from utils.models import InvoiceExtraction

    problems = []
    got = df.set_index("id")
    for i in ids:
        if i not in got.index:
            problems.append(f"{i}: missing row")
            continue
        row = got.loc[i]
        if row["disposition"] not in ("pay", "not_pay"):
            problems.append(f"{i}: disposition {row['disposition']!r}")
        try:
            InvoiceExtraction.model_validate_json(row["extraction"])
        except Exception as exc:  # noqa: BLE001 - report any parse/validation error
            problems.append(f"{i}: extraction invalid ({str(exc).splitlines()[0][:80]})")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdfs", type=Path, required=True, help="folder with the final invoice PDFs")
    ap.add_argument("--template", type=Path, help="submission template CSV (id column); defines ids and order")
    ap.add_argument("--out", type=Path, required=True, help="where to write the submission CSV")
    ap.add_argument("--split", default="final", help="name of the data/<split> folder to use (default: final)")
    a = ap.parse_args()
    t0 = time.time()
    os.chdir(ROOT)
    print("1/4 checks", flush=True)
    preflight(a.split)

    print("2/4 PDFs", flush=True)
    found = stage_pdfs(a.pdfs.resolve(), a.split)
    ids = pd.read_csv(a.template, dtype=str)["id"].tolist() if a.template else found
    missing_pdf = sorted(set(ids) - set(found))
    if missing_pdf:
        fail(f"{len(missing_pdf)} ids of the template have no PDF, e.g. {missing_pdf[:3]}")
    print(f"  {len(ids)} invoices to decide ({len(found)} PDFs staged in data/{a.split})", flush=True)

    print("3/4 pipeline (OCR on the GPU, Apertus, re-read, decision, clean-up)", flush=True)
    raw = ROOT / "logs" / f"{a.split}_raw.csv"
    log = ROOT / "logs" / f"{a.split}_run.log"
    log.unlink(missing_ok=True)
    for attempt in (1, 2):
        run_pipeline(a.split, raw, log)
        df = pd.read_csv(raw, dtype=str, keep_default_na=False) if raw.exists() else pd.DataFrame(columns=["id"])
        problems = check(df, ids)
        if not problems:
            break
        print(f"  attempt {attempt}: {len(problems)} problems, e.g. {problems[:3]}" +
              ("; retrying (cached work is reused)" if attempt == 1 else ""), flush=True)
    else:
        fail(f"{len(problems)} invoices still have problems after a retry; see {log}. "
             "Nothing was written to --out.")

    print("4/4 write", flush=True)
    out = df.set_index("id").loc[ids].reset_index()[["id", "extraction", "disposition"]]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(a.out, index=False)
    calls = sum(1 for line in log.read_text().splitlines() if "POST https" in line)
    pay = int((out.disposition == "pay").sum())
    print(f"\nREADY: {a.out}\n  {len(out)} rows · pay {pay} · not_pay {len(out) - pay} · "
          f"Apertus calls this run {calls} · {time.time() - t0:.0f} s", flush=True)
    print(json.dumps({"rows": len(out), "pay": pay, "not_pay": len(out) - pay}), flush=True)


if __name__ == "__main__":
    main()
