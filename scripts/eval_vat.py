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
import json
import re
import sys

import pandas as pd

from apay.config import ROOT, settings
from apay.decide import CompanyDB, reasons
from apay.vat import VatBlock, check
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
    s = settings()
    model = re.sub(r"[^0-9A-Za-z.]+", "-", s.llm_name).strip("-")
    tr = pd.read_csv(s.data_dir / "train.csv").set_index("id")
    art = s.artifacts_dir / "train"

    def cached(stage: str, doc_id: str):
        p = art / stage / f"{doc_id}.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    rows = []
    for doc_id in ids_file.read_text().split():
        raw = cached(f"vat_{backend}_{model}", doc_id)
        ex = cached(f"extract_{backend}_{model}", doc_id) or {}
        qr = cached("qr", doc_id) or {}
        # The printed total as the pipeline knows it: QR amount, else the main extraction.
        total = qr.get("amount") if qr.get("amount") is not None else ex.get("total")
        why = check(VatBlock.model_validate(raw), total=total) if raw else []
        rows.append({"id": doc_id, "truth": tr.disposition[doc_id], "fires": bool(why),
                     "read": raw is not None, "why": "; ".join(why)})
    df = pd.DataFrame(rows)
    print(pd.crosstab(df.truth, df.fires, margins=True))
    print("\nfalse refusals (pay, rule fires):")
    print(df[(df.truth == "pay") & df.fires][["id", "why"]].to_string(index=False))
    print("\nmisses (not_pay, rule silent):")
    print(df[(df.truth == "not_pay") & ~df.fires][["id", "read"]].to_string(index=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "score"])
    ap.add_argument("--ocr-backend", default="rapidocr")
    ap.add_argument("--holdout", action="store_true", help="score the held-out pay sample")
    a = ap.parse_args()
    sample() if a.cmd == "sample" else score(a.ocr_backend, HOLDOUT if a.holdout else IDS)
