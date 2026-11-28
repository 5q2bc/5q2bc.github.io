#!/usr/bin/env python3
"""Generate Open Graph images for every page of the built site.

How it works
------------
The Zola templates emit ``og:image`` / ``og:title`` meta tags for every
page.  This script scans the *built* HTML (``public/`` by default) for
those tags and renders one 1200x630 PNG per distinct ``og:image`` URL,
written to the exact path the URL points at inside the build output.

Because the templates are the single source of truth for the image URL,
this script never has to reproduce Zola's slugification (which
transliterates Japanese titles) -- whatever path a page advertises is
the path that gets generated.

Usage:
    python3 scripts/generate_og.py [public_dir]

Requirements: Pillow, and a Japanese-capable font (Noto Sans CJK).
In CI: ``pip install Pillow`` + ``apt-get install fonts-noto-cjk``.
Font paths can be overridden with OG_FONT_BOLD / OG_FONT_REGULAR.
"""

from __future__ import annotations

import glob
import html
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1200, 630
BG = (255, 255, 255)
INK = (17, 17, 17)          # near-black, matches the site's text colour
MUTED = (110, 110, 110)
ACCENT = (232, 73, 15)      # Signal Orange #E8490F -- the site's sole accent

FRAME = 24                  # orange frame thickness
PAD = 80                    # inner padding from the canvas edge
TITLE_MAX_WIDTH = WIDTH - 2 * PAD
TITLE_TOP = 168
TITLE_BOTTOM = 452          # title block must end above this y


# ---------------------------------------------------------------- fonts

def _fc_match(family: str) -> str | None:
    try:
        out = subprocess.run(
            ["fc-match", "-f", "%{file}", family],
            capture_output=True, text=True, timeout=10,
        )
        path = out.stdout.strip()
        return path if path and os.path.exists(path) else None
    except Exception:
        return None


def find_font(env_var: str, bold: bool) -> str:
    override = os.environ.get(env_var)
    if override and os.path.exists(override):
        return override
    name = "NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc"
    candidates = [
        f"/usr/share/fonts/opentype/noto/{name}",
        f"/usr/share/fonts/truetype/noto/{name}",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    hits = sorted(glob.glob(f"/usr/share/fonts/**/{name}", recursive=True))
    if hits:
        return hits[0]
    matched = _fc_match("Noto Sans CJK JP:bold" if bold else "Noto Sans CJK JP")
    if matched:
        return matched
    raise SystemExit(
        f"Japanese font not found ({name}). "
        "Install fonts-noto-cjk or set " + env_var + "."
    )


FONT_BOLD_PATH: str = ""
FONT_REGULAR_PATH: str = ""


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    # Index 0 of the Ubuntu NotoSansCJK .ttc is the JP face.
    return ImageFont.truetype(path, size=size, index=0)


# ---------------------------------------------------------------- drawing

def draw_spaced(draw: ImageDraw.ImageDraw, xy, text: str,
                fnt, fill, spacing: int = 6) -> float:
    """Draw text with manual letter-spacing; return the x end position."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + spacing
    return x - spacing


def text_width_spaced(draw, text: str, fnt, spacing: int = 6) -> float:
    if not text:
        return 0
    return sum(draw.textlength(ch, font=fnt) for ch in text) + spacing * (len(text) - 1)


_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*|\s+|.")

# Characters that must not start a line (kinsoku shori, simplified):
# small kana, prolonged sound mark, closing brackets and punctuation.
_NO_LINE_START = set("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮー"
                     "、。，．・：；？！）］｝」』】〉》")


def wrap_title(draw, title: str, fnt, max_width: int) -> list[str]:
    """Greedy wrap: ASCII words stay intact, CJK wraps per character."""
    lines: list[str] = []
    current = ""
    for token in _TOKEN_RE.findall(title):
        if token.isspace():
            if current and not current.endswith(" "):
                candidate = current + " "
                if draw.textlength(candidate, font=fnt) <= max_width:
                    current = candidate
            continue
        candidate = current + token
        if draw.textlength(candidate, font=fnt) <= max_width or token in _NO_LINE_START:
            # Kinsoku: a prohibited line-start character stays glued to
            # the previous line even if it slightly exceeds the width.
            current = candidate
        else:
            if current.strip():
                lines.append(current.strip())
            current = token
    if current.strip():
        lines.append(current.strip())
    return lines


def fit_title(draw, title: str):
    """Largest font size (from a fixed scale) whose wrap fits the block."""
    for size in (76, 68, 60, 54, 48, 42, 36):
        fnt = font(FONT_BOLD_PATH, size)
        lines = wrap_title(draw, title, fnt, TITLE_MAX_WIDTH)
        line_height = int(size * 1.28)
        if len(lines) <= 3 and TITLE_TOP + line_height * len(lines) <= TITLE_BOTTOM + line_height * 0.35:
            return fnt, lines, line_height
    fnt = font(FONT_BOLD_PATH, 36)
    lines = wrap_title(draw, title, fnt, TITLE_MAX_WIDTH)[:3]
    return fnt, lines, int(36 * 1.28)


def render(title: str, out_path: Path) -> None:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)

    # Orange frame (the screenshot-style border, in the site's accent).
    draw.rectangle([0, 0, WIDTH - 1, HEIGHT - 1], outline=ACCENT, width=FRAME)

    # Header row: orange tick + site name, spec label on the right.
    header_font = font(FONT_BOLD_PATH, 27)
    label_font = font(FONT_REGULAR_PATH, 22)
    tick_y = 76
    draw.rectangle([PAD, tick_y + 2, PAD + 15, tick_y + 17], fill=ACCENT)
    draw_spaced(draw, (PAD + 30, tick_y - 4), "KAUAI TECH-BLOG", header_font, INK)
    right_label = "OGP / 1200 x 630"
    right_w = text_width_spaced(draw, right_label, label_font, spacing=3)
    draw_spaced(draw, (WIDTH - PAD - right_w, tick_y), right_label, label_font, MUTED, spacing=3)

    # Title.
    title_font, lines, line_height = fit_title(draw, title)
    y = TITLE_TOP
    for line in lines:
        draw.text((PAD, y), line, font=title_font, fill=INK)
        y += line_height

    # Footer row: rule + author / domain.
    rule_y = 500
    draw.line([(PAD, rule_y), (WIDTH - PAD, rule_y)], fill=ACCENT, width=5)
    author_font = font(FONT_BOLD_PATH, 30)
    domain_font = font(FONT_REGULAR_PATH, 26)
    draw.text((PAD, rule_y + 34), "kauai", font=author_font, fill=INK)
    domain = "5q2bc.github.io"
    dw = draw.textlength(domain, font=domain_font)
    draw.text((WIDTH - PAD - dw, rule_y + 38), domain, font=domain_font, fill=MUTED)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)


# ---------------------------------------------------------------- scanning

_META_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")


def _attrs(tag: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for m in _ATTR_RE.finditer(tag):
        value = next(g for g in m.groups()[1:] if g is not None)
        attrs[m.group(1).lower()] = html.unescape(value)
    return attrs


def collect_targets(public_dir: Path) -> dict[str, str]:
    """Map image path (relative to public_dir) -> title, from built HTML."""
    targets: dict[str, str] = {}
    for html_file in sorted(public_dir.rglob("*.html")):
        text = html_file.read_text(encoding="utf-8", errors="ignore")
        image_url: str | None = None
        title: str | None = None
        for tag in _META_RE.findall(text):
            attrs = _attrs(tag)
            prop = attrs.get("property", "")
            if prop == "og:image" and attrs.get("content"):
                image_url = attrs["content"]
            elif prop == "og:title" and attrs.get("content"):
                title = attrs["content"]
        if not image_url:
            continue
        rel = urlparse(image_url).path.lstrip("/")
        if not rel.lower().endswith((".png", ".jpg", ".jpeg")):
            continue
        if rel not in targets:
            targets[rel] = title or "kauai tech-blog"
    return targets


def main() -> int:
    global FONT_BOLD_PATH, FONT_REGULAR_PATH
    public_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "public")
    if not public_dir.is_dir():
        print(f"error: build output directory not found: {public_dir}", file=sys.stderr)
        return 1

    FONT_BOLD_PATH = find_font("OG_FONT_BOLD", bold=True)
    FONT_REGULAR_PATH = find_font("OG_FONT_REGULAR", bold=False)

    targets = collect_targets(public_dir)
    if not targets:
        print("error: no og:image tags found in the built HTML", file=sys.stderr)
        return 1

    for rel, title in sorted(targets.items()):
        out = public_dir / rel
        render(title, out)
        print(f"generated {rel}  <- {title}")
    print(f"done: {len(targets)} image(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
