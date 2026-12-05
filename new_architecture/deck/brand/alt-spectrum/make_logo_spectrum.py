"""Prism AI logo: a real prism. One beam enters, bends toward the base inside the glass, and leaves as a spectrum,
red bent least (top), violet bent most (bottom). One raw invoice in, clear separated answers out.

    python deck/brand/make_logo.py            # writes deck/brand/*.svg and *.png (brand-board.html shows them all)

Wordmark is Archivo ExtraBold converted to outlines (no font needed to view the SVGs).
Font file: $PITCH_FONTS/Archivo.ttf (default D:/claude_tmp/fonts).
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

OUT = Path(__file__).resolve().parent
FONT = Path(os.environ.get("PITCH_FONTS", "D:/claude_tmp/fonts")) / "Archivo.ttf"

INK, NAVY, TEAL, IVORY, SAND = "#222B3E", "#1D375F", "#306472", "#F6F1E8", "#EABF9F"
SPECTRUM = ["#C0392B", "#E07B39", "#E9B949", "#4F9A6B", "#2F7A93", "#2B4C8C", "#6A4C93"]


# ------------------------------------------------------------------ geometry of the mark (170 x 120 box)
def mark_parts(dark: bool, simple: bool = False) -> str:
    """The mark in a 170 x 120 box. simple=True: fewer, thicker parts for icon sizes."""
    side = 100.0 if simple else 94.0
    h = side * math.sqrt(3) / 2
    bx, by = (14.0, 108.0) if simple else (22.0, 106.0)
    A, B, C = (bx + side / 2, by - h), (bx, by), (bx + side, by)
    lerp = lambda p, q, t: (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
    P = lerp(B, A, .46)                                    # entry point on the left face
    Qt, Qb = lerp(A, C, .48), lerp(A, C, .70)              # exit window on the right face
    x0 = 0.0
    y0 = P[1] + (P[0] - x0) * math.tan(math.radians(13))   # beam rises toward the prism
    cols = [SPECTRUM[i] for i in (0, 1, 2, 4, 6)] if simple else SPECTRUM
    n = len(cols)
    lo, hi_ = (4, 34) if simple else (5, 33)               # red bends least, violet most
    angs = [lo + (hi_ - lo) * i / n for i in range(n + 1)]
    starts = [lerp(Qt, Qb, i / n) for i in range(n + 1)]
    X = 170.0
    ends = [(X, st[1] + (X - st[0]) * math.tan(math.radians(a))) for st, a in zip(starts, angs)]
    gap = .0 if simple else .55                            # each colour its own ray: a hairline apart
    f = lambda p: f"{p[0]:.2f},{p[1]:.2f}"
    bands = []
    for i in range(n):
        s0, s1, e0, e1 = starts[i], starts[i + 1], ends[i], ends[i + 1]
        e0, e1 = (e0[0], e0[1] + gap), (e1[0], e1[1] - gap)
        bands.append(f'<polygon points="{f(s0)} {f(s1)} {f(e1)} {f(e0)}" fill="{cols[i]}"/>')
    stroke = IVORY if dark else NAVY
    beam = IVORY if dark else INK
    sw = 5.2 if simple else 3.2
    g0, g1 = (("#FFFFFF", .22), ("#FFFFFF", .05)) if dark else (("#FFFFFF", 1), ("#D6DEE8", 1))
    gid = "g" + ("d" if dark else "l") + ("s" if simple else "")
    tri = f"{f(A)} {f(B)} {f(C)}"
    inner = "" if simple else (f'<polygon points="{f(P)} {f(Qt)} {f(Qb)}" fill="url(#{gid}f)" opacity="{.8 if dark else .6}"/>')
    hi = (lerp(B, A, .18), lerp(B, A, .82))
    off = 4.2
    hl = "" if simple else (f'<line x1="{hi[0][0]+off:.2f}" y1="{hi[0][1]-1:.2f}" x2="{hi[1][0]+off*.55:.2f}" y2="{hi[1][1]+1.5:.2f}" '
                            f'stroke="#FFFFFF" stroke-opacity="{.4 if dark else .95}" stroke-width="1.6"/>')
    return f'''<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1">
<stop offset="0" stop-color="{g0[0]}" stop-opacity="{g0[1]}"/><stop offset="1" stop-color="{g1[0]}" stop-opacity="{g1[1]}"/></linearGradient>
<linearGradient id="{gid}f" x1="0" y1="0" x2="0" y2="1">{"".join(f'<stop offset="{i/(n-1):.3f}" stop-color="{c}"/>' for i, c in enumerate(cols))}</linearGradient></defs>
<line x1="{x0:.2f}" y1="{y0:.2f}" x2="{P[0]:.2f}" y2="{P[1]:.2f}" stroke="{beam}" stroke-width="{sw + .4:.1f}"/>
{"".join(bands)}
<polygon points="{tri}" fill="url(#{gid})"/>
{inner}{hl}
<polygon points="{tri}" fill="none" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="miter"/>'''


# ------------------------------------------------------------------ wordmark as outlines
_font = None
def wordmark(text_parts, size: float, x: float, baseline: float, track: float = -.02) -> tuple[str, float]:
    """text_parts: [(text, colour)]. Returns (svg paths, end x)."""
    global _font
    if _font is None:
        f = TTFont(str(FONT))
        _font = instantiateVariableFont(f, {"wght": 800, "wdth": 100})
    gs, cmap = _font.getGlyphSet(), _font.getBestCmap()
    upm = _font["head"].unitsPerEm
    s = size / upm
    hmtx = _font["hmtx"]
    out = []
    for txt, col in text_parts:
        for ch in txt:
            g = cmap[ord(ch)]
            pen = SVGPathPen(gs)
            gs[g].draw(TransformPen(pen, (s, 0, 0, -s, x, baseline)))
            d = pen.getCommands()
            if d:
                out.append(f'<path d="{d}" fill="{col}"/>')
            x += hmtx[g][0] * s + track * size
    return "".join(out), x


def cap_height(size: float) -> float:
    os2 = _font["OS/2"] if _font else None
    return size * (os2.sCapHeight / _font["head"].unitsPerEm) if os2 else size * .7


def svg(w, h, body, bg=None):
    rect = f'<rect width="{w}" height="{h}" fill="{bg}"/>' if bg else ""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}">{rect}{body}</svg>\n'


def build():
    files = {}
    for dark in (False, True):
        sfx = "-dark" if dark else ""
        files[f"prism-ai-mark{sfx}.svg"] = svg(194, 150, f'<g transform="translate(12,8)">{mark_parts(dark)}</g>', NAVY if dark else None)
        # horizontal lockup: mark, then the wordmark on the prism's baseline
        wordmark([("x", INK)], 10, 0, 0)                         # loads the font
        size = 86
        ch = cap_height(size)
        base = 106.0
        txt, endx = wordmark([("Prism", IVORY if dark else INK), (" ", INK), ("AI", SAND if dark else TEAL)], size, 186, base)
        top, bottom, pad = 10.0, 134.0, 14.0     # apex at y 24.6, violet ray ends near y 126
        W = endx + 2 * pad
        body = f'<g transform="translate({pad},{-top:.2f})">{mark_parts(dark)}{txt}</g>'
        files[f"prism-ai-logo{sfx}.svg"] = svg(W, bottom - top, body, NAVY if dark else None)
    # app icon: the mark on a navy square, for favicons and avatars
    files["prism-ai-icon.svg"] = svg(170, 170, f'<g transform="translate(17,12) scale(.8)">{mark_parts(True, simple=True)}</g>', NAVY)
    for name, s in files.items():
        (OUT / name).write_text(s, encoding="utf-8")
        print(OUT / name)
    return files


def to_png(files):
    """PNG exports through headless Chrome (exact SVG rendering, transparent background for the light versions)."""
    import re, shutil, subprocess
    chrome = os.environ.get("CHROME", "C:/Program Files/Google/Chrome/Application/chrome.exe")
    prof = OUT / "_chrome_profile"
    for name in files:
        stem = name[:-4]
        vw, vh = map(float, re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', files[name]).groups())
        W = 2400 if "logo" in stem else 1024
        H = round(W * vh / vw)
        page = OUT / "_render.html"
        page.write_text(f'<!DOCTYPE html><body style="margin:0;background:transparent"><img src="{name}" '
                        f'style="display:block;width:{W}px;height:{H}px"></body>', encoding="utf-8")
        subprocess.run([chrome, "--headless=new", "--disable-gpu", f"--user-data-dir={prof}", "--hide-scrollbars",
                        "--force-device-scale-factor=1", "--default-background-color=00000000", f"--window-size={W},{H}",
                        f"--screenshot={OUT / (stem + '.png')}", page.resolve().as_uri()], capture_output=True, timeout=90)
        page.unlink()
        print(OUT / (stem + ".png"), W, H)
    shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    to_png(build())
