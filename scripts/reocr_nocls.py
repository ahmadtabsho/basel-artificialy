"""Re-OCR every scanned page with the per-line orientation classifier disabled (it flipped short numeric boxes
180 degrees: '00098' -> '86000'). Keeps the page rotation found at ingest, the QR payloads and the Tesseract
text; the zoomed header/footer text is recomputed for documents that had it.
Writes outputs/reocr_changed.txt with the ids whose OCR text changed."""
import json
import os
import sys
import warnings
from concurrent.futures import ProcessPoolExecutor

warnings.filterwarnings("ignore")
sys.path.insert(0, __file__.rsplit("scripts", 1)[0])


def work(doc_id: str):
    os.environ.setdefault("OCR_THREADS", "2")
    import numpy as np
    import pymupdf

    from elsinore import ingest
    path = ingest.cache_path(doc_id)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw["digital"] or raw.get("nocls"):
        return doc_id, False
    doc = pymupdf.open(raw["file"])
    changed = False
    had_zoom = any(p.get("text3") is not None for p in raw["pages"])
    for p in raw["pages"]:
        if p["source"] != "ocr":
            continue
        page = doc[p["page"]]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(ingest.RENDER_SCALE, ingest.RENDER_SCALE), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
        if p.get("rotation"):
            img = np.ascontiguousarray(np.rot90(img, p["rotation"] // 90))
        lines, _ = ingest._run_ocr(img)
        text = "\n".join(l["text"] for l in lines)
        changed |= text != p["text"]
        p.update(lines=lines, text=text,
                 mean_score=float(np.mean([l["score"] for l in lines])) if lines else 0.0)
        p.pop("text3", None)
    raw["nocls"] = True
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    if had_zoom:
        ingest.add_zoom_ocr(ingest.load(doc_id))
    return doc_id, changed


if __name__ == "__main__":
    import pandas as pd

    from elsinore import config
    ids = pd.read_csv(config.TRAIN_CSV).id.tolist() + pd.read_csv(config.SUBMISSION_TEMPLATE).id.tolist()
    changed = []
    with ProcessPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 6) as ex:
        for i, (d, c) in enumerate(ex.map(work, ids), 1):
            if c:
                changed.append(d)
            if i % 50 == 0:
                print(f"[reocr] {i}/{len(ids)}  changed so far: {len(changed)}", flush=True)
    (config.OUT_DIR / "reocr_changed.txt").write_text("\n".join(changed), encoding="utf-8")
    print(f"[reocr] done: {len(changed)} documents with changed OCR text")
