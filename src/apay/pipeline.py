"""Run the stages over a split, with a JSON cache per document and stage.

    python -m apay.pipeline --split train --stages qr,ocr,extract,decide --limit 20
    python -m apay.pipeline --split test  --out submission.csv

A cached stage is skipped on rerun; pass --force <stage> to recompute it.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from tqdm.auto import tqdm

from utils.logging_setup import setup_logger
from utils.models import InvoiceExtraction

from . import documents, extract, ocr, qrbill, recheck
from .config import ROOT, settings
from .decide import CompanyDB, decide, reasons
from .normalize import numbers_in
from .vendor_dates import fix_issue_date

log = logging.getLogger(__name__)
STAGES = ("qr", "ocr", "extract", "lines", "vat", "recheck", "decide")


class Cache:
    def __init__(self, root: Path):
        self.root = root

    def path(self, stage: str, doc_id: str) -> Path:
        return self.root / stage / f"{doc_id}.json"

    def get(self, stage: str, doc_id: str):
        p = self.path(stage, doc_id)
        return json.loads(p.read_text()) if p.exists() else None

    def put(self, stage: str, doc_id: str, value) -> None:
        p = self.path(stage, doc_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value, ensure_ascii=False, indent=1, default=str))


def _text(cache: Cache, ocr_stage: str, doc_id: str) -> str:
    text = (cache.get(ocr_stage, doc_id) or {}).get("text", "")
    if footer := (cache.get("footer", doc_id) or {}).get("text"):
        text += f"\n\f\n[page headers/footers, high-resolution OCR]\n{footer}"
    return text


def _qr_obj(d: dict | None) -> qrbill.QrBill | None:
    return qrbill.QrBill(**d) if d else None


def run(split: str, stages=STAGES, limit: int | None = None, force=(), workers: int = 4,
        ocr_backend: str | None = None, ids: list[str] | None = None) -> pd.DataFrame:
    s = settings()
    backend = ocr_backend or s.ocr_backend
    ids = (ids or documents.list_ids(s.split_dir(split)))[:limit]
    cache = Cache(s.artifacts_dir / split)
    ocr_stage = f"ocr_{backend}"
    model = re.sub(r"[^0-9A-Za-z.]+", "-", s.llm_name).strip("-")
    # one cache per OCR x model x prompt version: experiments never mix
    ext_stage = f"extract_{backend}_{model}" + ("" if extract.PROMPT_VERSION == "v1" else f"_{extract.PROMPT_VERSION}")

    def need(stage, doc_id):
        return stage.split("_")[0] in force or cache.get(stage, doc_id) is None

    if "qr" in stages or "ocr" in stages:
        fn = ocr.get(backend)
        for doc_id in tqdm([i for i in ids if need("qr", i) or need(ocr_stage, i)], desc="qr+ocr"):
            doc = documents.load(s.split_dir(split) / f"{doc_id}.pdf", s.render_dpi)
            if "qr" in stages and need("qr", doc_id):
                bill = qrbill.decode(doc)
                cache.put("qr", doc_id, bill.to_dict() if bill else None)
            if "ocr" in stages and need(ocr_stage, doc_id):
                cache.put(ocr_stage, doc_id, {"backend": backend, "digital": doc.is_digital,
                                              "text": fn(doc)})

    if "ocr" in stages:  # high-res header/footer pass, only where no vendor UID was read
        from .normalize import find_uid
        from .ocr.footer import header_footer_text

        todo = [i for i in ids if need("footer", i)
                and not find_uid((cache.get(ocr_stage, i) or {}).get("text", ""))]
        for doc_id in tqdm(todo, desc="footer OCR"):
            doc = documents.load(s.split_dir(split) / f"{doc_id}.pdf", 72)
            cache.put("footer", doc_id, {"text": header_footer_text(doc)})

    if "extract" in stages:
        todo = [i for i in ids if need(ext_stage, i)]

        def work(doc_id):
            ex = extract.extract(_text(cache, ocr_stage, doc_id), _qr_obj(cache.get("qr", doc_id)))
            cache.put(ext_stage, doc_id, json.loads(ex.model_dump_json()))

        with ThreadPoolExecutor(workers) as pool:
            list(tqdm(pool.map(work, todo), total=len(todo), desc="extract (Apertus)"))

    lines_stage = f"lines_{backend}_{model}"
    if "lines" in stages:
        from .lines import extract_lines

        todo = [i for i in ids if need(lines_stage, i)]

        def work_lines(doc_id):
            text = (cache.get(ocr_stage, doc_id) or {}).get("text", "")
            cache.put(lines_stage, doc_id, extract_lines(text).model_dump())

        with ThreadPoolExecutor(workers) as pool:
            list(tqdm(pool.map(work_lines, todo), total=len(todo), desc="line items (Apertus)"))

    vat_stage = f"vat_{backend}_{model}"
    if "vat" in stages:
        from .vat import extract_vat

        todo = [i for i in ids if need(vat_stage, i)]

        def work_vat(doc_id):
            cache.put(vat_stage, doc_id, extract_vat(_text(cache, ocr_stage, doc_id)).model_dump())

        with ThreadPoolExecutor(workers) as pool:
            list(tqdm(pool.map(work_vat, todo), total=len(todo), desc="VAT block (Apertus)"))

    reread_stage = f"recheck_{model}"

    def _reread(doc_id: str, allowed: bool) -> recheck.Amounts | None:
        """Second read (300-dpi RapidOCR + Apertus on the disputed amounts), cached."""
        if need("ocr300", doc_id) or need(reread_stage, doc_id):
            if not allowed:
                return None
            if need("ocr300", doc_id):
                doc = documents.load(s.split_dir(split) / f"{doc_id}.pdf", 72)
                cache.put("ocr300", doc_id, {"text": recheck.page_text(doc)})
            cache.put(reread_stage, doc_id,
                      recheck.reread_amounts(cache.get("ocr300", doc_id)["text"]).model_dump())
        return recheck.Amounts.model_validate(cache.get(reread_stage, doc_id))

    rows = []
    db = CompanyDB.load(s.db_path)
    for doc_id in ids:
        raw = cache.get(ext_stage, doc_id)
        ex = InvoiceExtraction.model_validate(raw) if raw else InvoiceExtraction()
        qr = _qr_obj(cache.get("qr", doc_id))
        # Re-apply the (idempotent) deterministic clean-up, so a fix to normalize.py reaches
        # cached extractions without asking Apertus again.
        ex = extract.merge_qr(extract.normalize(ex, _text(cache, ocr_stage, doc_id)), qr)
        ex = fix_issue_date(ex, _text(cache, ocr_stage, doc_id), db)
        disposition, why = decide(ex, db, qr)
        vat = cache.get(vat_stage, doc_id) or {}
        vat_total = vat.get("vat_total")
        line_vats = [x["amount"] for x in vat.get("lines", []) if x.get("amount") is not None]
        first_vats = [vat_total] + ([round(sum(line_vats), 2)] if line_vats else [])
        rates = [x["rate"] for x in vat.get("lines", []) if x.get("rate") is not None]
        if vat_total is not None and len(set(rates)) > 1:  # a printed VAT total of the main rate only
            main = max(set(rates), key=rates.count)
            other = [x["amount"] for x in vat["lines"]
                     if x.get("rate") not in (None, main) and x.get("amount") is not None]
            if other:
                first_vats.append(round(vat_total + sum(other), 2))
        if recheck.needed(why, ex, vat_total):
            again = _reread(doc_id, "recheck" in stages)
            if again is not None:
                printed = numbers_in(_text(cache, ocr_stage, doc_id)) | numbers_in(
                    cache.get("ocr300", doc_id)["text"])
                ex, why = recheck.second_opinion(ex, first_vats, again, printed,
                                                 lambda e, qr=qr: reasons(e, db, qr),
                                                 multi_rate=len(set(rates)) > 1)
                disposition = "not_pay" if why else "pay"
        rows.append({"id": doc_id, "extraction": ex.model_dump_json(),
                     "disposition": disposition, "reasons": "; ".join(why)})
    return pd.DataFrame(rows)


def write_submission(df: pd.DataFrame, out: Path) -> Path:
    df[["id", "extraction", "disposition"]].to_csv(out, index=False)
    log.info("wrote %d rows to %s", len(df), out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test")
    ap.add_argument("--stages", default=",".join(STAGES))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--force", default="")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--ocr-backend")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--dev", action="store_true", help="only the fixed dev sample of train")
    a = ap.parse_args()
    setup_logger(ROOT / "logs")
    ids = None
    if a.dev:
        from .evaluate import dev_ids
        ids = dev_ids()
    df = run(a.split, a.stages.split(","), a.limit, tuple(filter(None, a.force.split(","))),
             a.workers, a.ocr_backend, ids)
    write_submission(df, a.out or ROOT / f"{a.split}_submission.csv")


if __name__ == "__main__":
    main()
