"""PrismAI logo for light backgrounds: the faceted prism from the brand image (D:/Untitled.jpg), redrawn as vectors.

    python deck/brand/make_logo.py        # writes deck/brand/prismai-*.svg and *.png

Facets follow the original: cyan and blue on the left, pink, orange and yellow on the right, violet and magenta
at the base, meeting at the centre. The wordmark PRISMAI is Montserrat SemiBold in ink, converted to outlines,
so the SVGs need no font. Font file: $PITCH_FONTS/Montserrat.ttf (default D:/claude_tmp/fonts).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path(__file__).resolve().parent
FONT = Path(os.environ.get("PITCH_FONTS", "D:/claude_tmp/fonts")) / "Montserrat.ttf"
INK = "#16181D"

# geometry measured on the brand image (triangle 738 x 576 px), scaled to a 200-wide box
S = 200 / 738
def P(x, y):
    return ((x - 40) * S, (y - 42) * S)

A, B, C = P(406, 42), P(40, 618), P(778, 618)
G = P(406, 395)                       # where the facets meet
L, R = P(318, 335), P(494, 335)       # shoulders of the inner triangle
Lb, Rb, M = P(226, 510), P(586, 510), P(406, 510)
W, H = 200.0, 576 * S

# facet name, points, gradient line (x1, y1, x2, y2 in the box), stops
FACETS = [
    ("lo", [A, B, Lb, L], (60, 20, 20, 150), ["#8FF3F0", "#3FD0E6", "#1E8BE0"]),
    ("lu", [A, L, G], (85, 40, 100, 105), ["#3CC9DC", "#1D9FD6", "#1C6FD2"]),
    ("ru", [A, G, R], (100, 30, 112, 105), ["#E46AD8", "#F07CC2", "#FFB3B8"]),
    ("ro", [A, R, Rb, C], (115, 40, 190, 150), ["#FF9ECF", "#FFC15A", "#FF8A2A"]),
    ("lm1", [L, G, Lb], (70, 90, 95, 125), ["#1C64D6", "#2448C9"]),
    ("lm2", [G, M, Lb], (100, 105, 60, 130), ["#7F5CF0", "#5B3FD8"]),
    ("rm1", [R, G, Rb], (110, 90, 150, 125), ["#FF8F1F", "#F2552E"]),
    ("rm2", [G, M, Rb], (100, 105, 150, 130), ["#F0479A", "#D6338F"]),
    ("bl", [B, Lb, M], (20, 150, 100, 125), ["#3B5BE0", "#6A3FD6"]),
    ("br", [M, Rb, C], (100, 125, 190, 150), ["#E0368E", "#FF6A3D"]),
    ("bb", [B, M, C], (0, 150, 200, 150), ["#4F7BF0", "#8E4FE6", "#E44FB0", "#FF8BA0"]),
]


def f(p):
    return f"{p[0]:.2f},{p[1]:.2f}"


def mark(uid: str = "m") -> str:
    """The prism in a 200 x 156 box. uid keeps gradient ids unique when several marks share a page."""
    defs, polys = [], []
    for name, pts, (x1, y1, x2, y2), stops in FACETS:
        gid = f"{uid}{name}"
        st = "".join(f'<stop offset="{i / (len(stops) - 1):.2f}" stop-color="{c}"/>' for i, c in enumerate(stops))
        defs.append(f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">{st}</linearGradient>')
        polys.append(f'<polygon points="{" ".join(f(p) for p in pts)}" fill="url(#{gid})" stroke="url(#{gid})" stroke-width=".4"/>')
    edges = [(A, G), (L, G), (R, G), (G, M), (L, Lb), (R, Rb), (Lb, M), (M, Rb), (B, M), (M, C), (A, L), (A, R)]
    lines = "".join(f'<line x1="{a[0]:.2f}" y1="{a[1]:.2f}" x2="{b[0]:.2f}" y2="{b[1]:.2f}"/>' for a, b in edges)
    return (f'<defs>{"".join(defs)}</defs><g stroke-linejoin="round">{"".join(polys)}</g>'
            f'<g stroke="#FFFFFF" stroke-opacity=".45" stroke-width=".7" stroke-linecap="round">{lines}</g>')


_font = None
def word(text: str, size: float, x: float, base: float, track: float, col: str = INK) -> tuple[str, float]:
    global _font
    if _font is None:
        _font = instantiateVariableFont(TTFont(str(FONT)), {"wght": 600})
    gs, cmap, hm = _font.getGlyphSet(), _font.getBestCmap(), _font["hmtx"]
    k = size / _font["head"].unitsPerEm
    out = []
    for i, ch in enumerate(text):
        g = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x, base)))
        out.append(pen.getCommands())
        x += hm[g][0] * k + (track * size if i < len(text) - 1 else 0)
    return f'<path fill="{col}" d="{" ".join(out)}"/>', x


def cap(size: float) -> float:
    return size * _font["OS/2"].sCapHeight / _font["head"].unitsPerEm


def svg(w, h, body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.1f} {h:.1f}" width="{w:.0f}" height="{h:.0f}">{body}</svg>\n'


def build() -> dict[str, str]:
    files = {}
    pad = 4
    word("I", 10, 0, 0, 0)                                    # loads the font
    files["prismai-mark.svg"] = svg(W + 2 * pad, H + 2 * pad, f'<g transform="translate({pad},{pad})">{mark()}</g>')
    # horizontal lockup: wordmark cap height 40 % of the prism, sitting on the prism's base
    size = 0.40 * H / cap(1.0)
    txt, end = word("PRISMAI", size, W + 0.28 * H, H, .06)
    files["prismai-logo.svg"] = svg(end + 2 * pad, H + 2 * pad, f'<g transform="translate({pad},{pad})">{mark()}{txt}</g>')
    # stacked, as in the brand image: wordmark as wide as the prism's base
    tw = word("PRISMAI", 1.0, 0, 0, .08)[1]
    size2 = W * 1.05 / tw
    base = H + .30 * H + cap(size2)
    txt2, end2 = word("PRISMAI", size2, (W - W * 1.05) / 2, base, .08)
    files["prismai-logo-stacked.svg"] = svg(W * 1.05 + 2 * pad, base + 2 * pad,
                                            f'<g transform="translate({pad + W * .025:.2f},{pad})">{mark()}{txt2}</g>')
    # wordmark alone, for the app's top bar next to the mark
    wt, we = word("PRISMAI", 100, 0, cap(100), .06)
    files["prismai-word.svg"] = svg(we, cap(100), wt)
    # icon: the prism on a white rounded square, for favicons and app icons
    files["prismai-icon.svg"] = svg(240, 240, '<rect width="240" height="240" rx="52" fill="#FFFFFF"/>'
                                    f'<g transform="translate(20,{(240 - H) / 2 + 6:.1f})">{mark("i")}</g>')
    for name, s in files.items():
        (OUT / name).write_text(s, encoding="utf-8")
    return files


def to_png(files: dict[str, str]):
    """PNG exports through headless Chrome, transparent background."""
    chrome = os.environ.get("CHROME", "C:/Program Files/Google/Chrome/Application/chrome.exe")
    prof = OUT / "_chrome_profile"
    for name, s in files.items():
        vw, vh = map(float, re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', s).groups())
        Wp = 2400 if "logo" in name else 1024
        Hp = round(Wp * vh / vw)
        page = OUT / "_render.html"
        page.write_text(f'<!DOCTYPE html><body style="margin:0;background:transparent"><img src="{name}" '
                        f'style="display:block;width:{Wp}px;height:{Hp}px"></body>', encoding="utf-8")
        subprocess.run([chrome, "--headless=new", "--disable-gpu", f"--user-data-dir={prof}", "--hide-scrollbars",
                        "--force-device-scale-factor=1", "--default-background-color=00000000", f"--window-size={Wp},{Hp}",
                        f"--screenshot={OUT / name.replace('.svg', '.png')}", page.resolve().as_uri()],
                       capture_output=True, timeout=90)
        page.unlink()
        print(OUT / name.replace(".svg", ".png"), Wp, Hp)
    shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    to_png(build())
