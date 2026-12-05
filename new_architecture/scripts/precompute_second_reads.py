"""Second, independent reads for every flagged scan in the dataset (local OCR only, no Apertus).

    python scripts/precompute_second_reads.py            # flagged scans that lack text2 / text3
    python scripts/precompute_second_reads.py --workers 4

A hard rule on a scan only stops an invoice without appeal when the value behind it was really read
(elsinore/confirm.py). That needs a second read of the page: Tesseract (text2) and a zoomed re-OCR of the
header and footer bands (text3), both cached in cache/ocr/<id>.json exactly as the extraction rescue pass
caches them. Extractions are not touched; aux["confirm"] is filled from the OCR cache when it is read.
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from elsinore import config, ingest  # noqa: E402


def _needs(doc_id: str) -> bool:
    rec = ingest.load(doc_id)
    scans = [p for p in rec["pages"] if p["source"] == "ocr"]
    return bool(scans) and any(p.get("text2") is None or p.get("text3") is None for p in scans)


def _work(doc_id: str) -> tuple[str, float]:
    t = time.time()
    rec = ingest.load(doc_id)
    ingest.add_secondary_ocr(rec)
    ingest.add_zoom_ocr(rec)
    return doc_id, time.time() - t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    df = pd.read_csv(config.OUT_DIR / "features_pred.csv")
    flagged = df[df.hard.fillna("") != ""].id.tolist()
    todo = [d for d in flagged if ingest.cache_path(d).exists() and _needs(d)]
    print(f"[second-read] {len(flagged)} flagged documents, {len(todo)} scans need a second read", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_work, d) for d in todo]
        for i, f in enumerate(as_completed(futs), 1):
            try:
                d, s = f.result()
            except Exception as e:
                print(f"[second-read] ERROR {e!r}", flush=True)
                continue
            if i % 10 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"[second-read] {i}/{len(todo)}  {el / 60:.1f} min, eta {el / i * (len(todo) - i) / 60:.1f} min",
                      flush=True)


if __name__ == "__main__":
    main()
