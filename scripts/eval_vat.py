"""Rule D5 (VAT block adds up): build its evaluation sample and score it.

    python scripts/eval_vat.py sample         # writes experiments/vat_ids.txt
    python -m apay.pipeline --split train --stages qr,ocr,vat --ocr-backend rapidocr \
        --ids-file experiments/vat_ids.txt
    python scripts/eval_vat.py score --ocr-backend rapidocr

The sample: every `not_pay` that rules D0-D4 miss on the ground truth (the rule's target), every
`pay` whose total/subtotal is not exactly 1.081 (mixed or zero VAT: where a false refusal hides),
and random `pay` invoices up to 47.
"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from apay.config import ROOT, settings
from apay.decide import CompanyDB, reasons
from utils.models import InvoiceExtraction

IDS = ROOT / "experiments" / "vat_ids.txt"
HOLDOUT = ROOT / "experiments" / "vat_holdout_ids.txt"


def sample() -> None:
    s = settings()
    db = CompanyDB.load(s.db_path)
    tr = pd.read_csv(s.data_dir / "train.csv")
    ex = tr.extraction.map(InvoiceExtraction.model_validate_json)
    missed = [i for i, e, d in zip(tr.id, ex, tr.disposition) if d == "not_pay" and not reasons(e, db)]
    ratio = [e.total / e.subtotal if e.total and e.subtotal else None for e in ex]
    pay = tr.assign(ratio=ratio)[tr.disposition == "pay"]
    odd = pay[pay.ratio.round(4) != 1.081].id.tolist()
    rest = pay[~pay.id.isin(odd)].sample(max(0, 47 - len(odd)), random_state=0).id.tolist()
    ids = sorted(set(missed + odd + rest))
    IDS.write_text("\n".join(ids) + "\n")
    print(f"{len(missed)} missed not_pay, {len(odd)} odd-ratio pay, {len(rest)} random pay -> {IDS}")
    # Untouched while the rule was tuned: 60 other `pay` invoices, to measure false refusals.
    holdout = sorted(pay[~pay.id.isin(ids)].sample(60, random_state=1).id)
    HOLDOUT.write_text("\n".join(holdout) + "\n")
    print(f"{len(holdout)} held-out pay -> {HOLDOUT}")


def score(backend: str, ids_file=IDS) -> None:
    """Score D5 through the pipeline's own decision step (clean-up, grounding, QR total)."""
    from apay.pipeline import run

    tr = pd.read_csv(settings().data_dir / "train.csv").set_index("id")
    df = run("train", stages=("decide",), ocr_backend=backend, ids=ids_file.read_text().split())
    df["truth"] = df.id.map(tr.disposition)
    df["why"] = df.reasons.fillna("").map(
        lambda r: "; ".join(x for x in r.split("; ") if x.startswith("VAT block")))
    df["fires"] = df.why != ""
    print(pd.crosstab(df.truth, df.fires, margins=True))
    print("\nfalse refusals (pay, rule fires):")
    print(df[(df.truth == "pay") & df.fires][["id", "why"]].to_string(index=False))
    print("\nmisses (not_pay, rule silent):")
    print(df[(df.truth == "not_pay") & ~df.fires][["id"]].to_string(index=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "score"])
    ap.add_argument("--ocr-backend", default="rapidocr")
    ap.add_argument("--holdout", action="store_true", help="score the held-out pay sample")
    a = ap.parse_args()
    sample() if a.cmd == "sample" else score(a.ocr_backend, HOLDOUT if a.holdout else IDS)
