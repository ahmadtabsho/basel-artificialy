"""Few-shot examples for the extraction: the train invoices whose text is most like this one.

Vendors reuse their templates, so the nearest train invoice often has the same layout: it shows
the model where each field sits and how it is written. An invoice is never its own example.
"""

from collections.abc import Callable
from pathlib import Path

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from utils.models import InvoiceExtraction

from ..config import DATA_DIR, TRAIN_LABELS_PATH

MAX_EXAMPLE_CHARACTERS = 6000


class ExampleIndex:
    """The OCR text and the correct extraction of every train invoice, searchable by similarity."""

    def __init__(self, read_text: Callable[[Path], str]) -> None:
        labels = pd.read_csv(TRAIN_LABELS_PATH, dtype=str, keep_default_na=False)
        self._ids = list(labels["id"])
        self._extractions = {
            row.id: InvoiceExtraction.model_validate_json(row.extraction)
            for row in labels.itertuples()
        }
        self._texts = [read_text(DATA_DIR / "train" / f"{i}.pdf") for i in self._ids]
        self._vectorizer = TfidfVectorizer(sublinear_tf=True, min_df=1, ngram_range=(1, 2))
        self._matrix = self._vectorizer.fit_transform(self._texts)

    def nearest(
        self, text: str, k: int = 2, exclude_id: str | None = None
    ) -> list[tuple[str, InvoiceExtraction]]:
        """The k most similar train invoices, as (text, correct extraction)."""
        scores = linear_kernel(self._vectorizer.transform([text]), self._matrix)[0]
        ranked = sorted(range(len(self._ids)), key=lambda index: -scores[index])
        examples = []
        for index in ranked:
            if self._ids[index] == exclude_id:
                continue
            examples.append(
                (self._texts[index][:MAX_EXAMPLE_CHARACTERS], self._extractions[self._ids[index]])
            )
            if len(examples) == k:
                break
        return examples
