"""Stage 1: open a PDF, render its pages and read its text layer, if it has one."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PIL import Image

MIN_TEXT_CHARS = 50  # below this, a page has no usable text layer (scan or photo)


@dataclass
class Page:
    index: int
    image: Image.Image
    text: str

    @property
    def has_text_layer(self) -> bool:
        return len("".join(self.text.split())) >= MIN_TEXT_CHARS


@dataclass
class Document:
    id: str
    path: Path
    pages: list[Page]

    @property
    def is_digital(self) -> bool:
        return bool(self.pages) and all(p.has_text_layer for p in self.pages)


def load(path: Path, dpi: int = 200) -> Document:
    pages = []
    with pymupdf.open(path) as pdf:
        for i, page in enumerate(pdf):
            pix = page.get_pixmap(dpi=dpi)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            pages.append(Page(index=i, image=image, text=page.get_text("text", sort=True)))
    return Document(id=path.stem, path=path, pages=pages)


def list_ids(split_dir: Path) -> list[str]:
    return sorted(p.stem for p in split_dir.glob("*.pdf"))
