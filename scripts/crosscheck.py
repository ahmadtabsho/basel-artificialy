"""Dual-engine voting: re-extract scanned documents from Tesseract text only and compare with the main
(PP-OCR based) extraction. Disagreements point at OCR errors in one of the two channels.

    python scripts/crosscheck.py test        # or: train (to measure how often each side is right)
"""
import copy
import json
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

warnings.filterwarnings("ignore")
sys.path.insert(0, __file__.rsplit("scripts", 1)[0])
import pandas as pd  # noqa: E402

from elsinore import config, evaluate, extract, ingest  # noqa: E402


def alt_extraction(doc_id: str) -> dict | None:
    rec = ingest.load(doc_id)
    if rec["digital"]:
        return None
    ingest.add_secondary_ocr(rec)
    alt = copy.deepcopy(rec)
    for p in alt["pages"]:
        if p["source"] == "ocr":
            p["text"], p["lines"] = p.get("text2") or "", []
        p.pop("text2", None)
        p.pop("text3", None)
    spans = extract.llm_spans(alt)
    if spans.get("_error"):
        return None
    return extract.fuse(alt, spans)["extraction"]


if __name__ == "__main__":
    split = sys.argv[1] if len(sys.argv) > 1 else "test"
    ids = (pd.read_csv(config.SUBMISSION_TEMPLATE).id.tolist() if split == "test"
           else pd.read_csv(config.TRAIN_CSV).id.tolist())
    with ThreadPoolExecutor(8) as ex:
        alts = dict(zip(ids, ex.map(alt_extraction, ids)))
    rows = []
    for d in ids:
        if alts[d] is None:
            continue
        main = extract.load(d)["extraction"]
        for f in evaluate.FIELDS:
            a, b = evaluate.get(main, f), evaluate.get(alts[d], f)
            if not evaluate.same(a, b):
                rows.append(dict(id=d, field=f, main=a, alt=b))
    out = pd.DataFrame(rows)
    out.to_csv(config.OUT_DIR / f"crosscheck_{split}.csv", index=False)
    print(f"[crosscheck] {sum(v is not None for v in alts.values())} scanned docs, {len(out)} field disagreements")
    if split == "train" and len(out):
        gt = pd.read_csv(config.TRAIN_CSV).set_index("id")
        out["gt"] = [evaluate.get(json.loads(gt.extraction[r.id]), r.field) for r in out.itertuples()]
        out["main_ok"] = [evaluate.same(r.main, r.gt) for r in out.itertuples()]
        out["alt_ok"] = [evaluate.same(r.alt, r.gt) for r in out.itertuples()]
        print(out.groupby("field")[["main_ok", "alt_ok"]].agg(["sum", "count"]).to_string())
    print(out.to_string(index=False, max_colwidth=60))
