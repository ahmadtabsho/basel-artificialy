"""Zero-OCR 2-shot TF-IDF layout example retriever over digital and cached train invoices."""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pymupdf

from utils.models import InvoiceExtraction

logger = logging.getLogger(__name__)

MAX_EXAMPLE_CHARS = 5500
_TOKEN_RE = re.compile(r"[a-zA-Zäöüßàèéêîôûçìòù]{2,}")


def _tokenize_ngrams(text: str) -> list[str]:
    words = [m.group(0).lower() for m in _TOKEN_RE.finditer(text)]
    bigrams = [f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1)]
    return words + bigrams


def _load_available_train_texts(data_dir: Path, latin_cache_dir: Path, ids: list[str]) -> dict[str, str]:
    """Load train texts from Latin OCR cache and native digital PDFs without running slow OCR."""
    bundle_cache = latin_cache_dir / "train_example_texts.json"
    train_cache = latin_cache_dir / "train"
    n_cached = len(list(train_cache.glob("*.json"))) if train_cache.exists() else 0
    if bundle_cache.exists():
        saved = json.loads(bundle_cache.read_text(encoding="utf-8"))
        if saved.get("n_cached") == n_cached and isinstance(saved.get("texts"), dict):
            return saved["texts"]

    texts: dict[str, str] = {}
    train_pdf_dir = data_dir / "train"

    for doc_id in ids:
        cpath = train_cache / f"{doc_id}.json"
        if cpath.exists():
            data = json.loads(cpath.read_text(encoding="utf-8"))
            pages = data.get("pages_text", [])
            txt = "\n\n".join(f"--- PAGE {i + 1} ---\n{p}" for i, p in enumerate(pages)).strip()
            if len(txt) > 50:
                texts[doc_id] = txt
                continue

        pdf_path = train_pdf_dir / f"{doc_id}.pdf"
        if pdf_path.exists():
            doc = pymupdf.open(pdf_path)
            try:
                native = [page.get_text("text").strip() for page in doc]
                if sum(len(p) for p in native) > 50:
                    texts[doc_id] = "\n\n".join(
                        f"--- PAGE {i + 1} ---\n{p}" for i, p in enumerate(native)
                    )
            finally:
                doc.close()

    latin_cache_dir.mkdir(parents=True, exist_ok=True)
    bundle_cache.write_text(
        json.dumps({"n_cached": n_cached, "texts": texts}, ensure_ascii=False),
        encoding="utf-8",
    )
    return texts


class ExampleIndex:
    """Pure-NumPy sublinear TF-IDF cosine retriever over ready train invoices."""

    def __init__(self, data_dir: Path, latin_cache_dir: Path) -> None:
        labels_df = pd.read_csv(data_dir / "train.csv", dtype=str, keep_default_na=False)
        all_ids = list(labels_df["id"])
        extractions = {
            row.id: InvoiceExtraction.model_validate_json(row.extraction)
            for row in labels_df.itertuples()
        }
        raw_texts = _load_available_train_texts(data_dir, latin_cache_dir, all_ids)

        self._ids = sorted(raw_texts.keys())
        self._texts = [raw_texts[i] for i in self._ids]
        self._extractions = [extractions[i] for i in self._ids]

        # Build vocabulary & IDF
        doc_tokens = [_tokenize_ngrams(t) for t in self._texts]
        df_counts: Counter[str] = Counter()
        for toks in doc_tokens:
            df_counts.update(set(toks))

        n_docs = max(len(self._ids), 1)
        self._vocab = {term: idx for idx, term in enumerate(df_counts.keys())}
        idf = np.zeros(len(self._vocab), dtype=np.float32)
        for term, idx in self._vocab.items():
            idf[idx] = math.log((1.0 + n_docs) / (1.0 + df_counts[term])) + 1.0
        self._idf = idf

        mat = np.zeros((len(self._ids), len(self._vocab)), dtype=np.float32)
        for row_idx, toks in enumerate(doc_tokens):
            tf = Counter(toks)
            for term, cnt in tf.items():
                col = self._vocab[term]
                mat[row_idx, col] = (1.0 + math.log(cnt)) * idf[col]
            norm = np.linalg.norm(mat[row_idx])
            if norm > 0:
                mat[row_idx] /= norm
        self._matrix = mat
        logger.info("Indexed %d ready train invoices for 2-shot TF-IDF retrieval.", len(self._ids))

    def nearest(
        self, text: str, k: int = 2, exclude_id: str | None = None
    ) -> list[tuple[str, InvoiceExtraction]]:
        """Return the `k` most similar train `(text, extraction)` pairs, excluding `exclude_id`."""
        if not self._ids or k <= 0:
            return []
        vec = np.zeros(len(self._vocab), dtype=np.float32)
        tf = Counter(_tokenize_ngrams(text))
        for term, cnt in tf.items():
            col = self._vocab.get(term)
            if col is not None:
                vec[col] = (1.0 + math.log(cnt)) * self._idf[col]
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec /= norm

        scores = self._matrix @ vec
        ranked = np.argsort(-scores)
        out: list[tuple[str, InvoiceExtraction]] = []
        for idx in ranked:
            doc_id = self._ids[int(idx)]
            if doc_id == exclude_id:
                continue
            out.append((self._texts[int(idx)][:MAX_EXAMPLE_CHARS], self._extractions[int(idx)]))
            if len(out) == k:
                break
        return out
