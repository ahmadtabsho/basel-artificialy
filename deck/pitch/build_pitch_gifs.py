"""The deck GIFs from deck/build_gifs.py, redrawn in the PrismAI pitch palette (ivory, navy, teal, bronze; square corners).

    python deck/pitch/build_pitch_gifs.py robust
    python deck/pitch/build_pitch_gifs.py agent

Same data and frames as build_gifs.py (real pipeline output, recorded agent run); only colours, fonts and corners change.
Fonts: Archivo, Inter, JetBrains Mono (OFL), looked up in $PITCH_FONTS (default D:/claude_tmp/fonts).
"""
from __future__ import annotations

import inspect
import os
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import build_gifs as B  # noqa: E402

FONTS = Path(os.environ.get("PITCH_FONTS", "D:/claude_tmp/fonts"))
B.OUT = HERE / "assets"
B.OUT.mkdir(parents=True, exist_ok=True)

# palette of the pitch deck
B.BG, B.TINT, B.LINE = (246, 241, 232), (239, 231, 218), (220, 209, 192)
B.INK, B.SOFT = (34, 43, 62), (133, 127, 116)
B.BRAND, B.PAY, B.STOP = (29, 55, 95), (48, 100, 114), (176, 58, 46)
B.TINT_PAY, B.TINT_STOP = (222, 232, 229), (243, 224, 216)


@lru_cache(maxsize=None)
def _font(name: str, size: int):
    table = {"calibri.ttf": ("Inter", [min(32, size), 420]), "calibrib.ttf": ("Inter", [min(32, size), 700]),
             "consola.ttf": ("JetBrainsMono", [500]), "consolab.ttf": ("JetBrainsMono", [700])}
    if name not in table:
        return ImageFont.truetype("C:/Windows/Fonts/" + name, size)
    fam, axes = table[name]
    if fam == "Inter" and name == "calibrib.ttf" and size >= 28:     # headings in the deck's display face
        fam, axes = "Archivo", [800, 100]
    f = ImageFont.truetype(str(FONTS / f"{fam}.ttf"), size)
    f.set_variation_by_axes(axes)
    return f


B.font = lambda name, size: _font(name, size)

# poster style: square corners and square markers
ImageDraw.ImageDraw.rounded_rectangle = lambda self, xy, radius=0, fill=None, outline=None, width=1, **k: \
    self.rectangle(xy, fill=fill, outline=outline, width=width)
ImageDraw.ImageDraw.ellipse = lambda self, xy, fill=None, outline=None, width=1: \
    self.rectangle(xy, fill=fill, outline=outline, width=width)

# the agent figure keeps its terminal colours inside the function: swap them for the deck's
src = inspect.getsource(B.agent)
for a, b in {"(17, 24, 39), (229, 231, 235), (148, 163, 184)": "(29, 55, 95), (246, 241, 232), (176, 186, 202)",
             "(165, 180, 252)": "(234, 191, 159)", "(134, 239, 172)": "(167, 214, 203)", "(252, 165, 165)": "(246, 176, 158)",
             "(185, 28, 28)": "(176, 58, 46)", "font(BOLD if cur else REG, 23)": "font(BOLD if cur else REG, 20)"}.items():
    assert a in src, a
    src = src.replace(a, b)
exec(compile(src, B.__file__, "exec"), B.__dict__)

if __name__ == "__main__":
    {"robust": B.robust, "agent": B.agent}[sys.argv[1]]()
