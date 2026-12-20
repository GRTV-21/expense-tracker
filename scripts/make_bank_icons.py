"""Build the round bank icons in app/web/static/banks/ from the wordmarks in banks/originales/.

Each icon is a circle in the bank's color with its mark in white. To add a bank, put its logo SVG in
originales/, add a line to ICONS (background color, the part of the logo to keep as x y w h, size)
and run:

    python scripts/make_bank_icons.py
"""
import re, sys
from pathlib import Path

d = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "app" / "web" / "static" / "banks"
# name: (background, crop viewBox x y w h, mark width as share of 96)
ICONS = {
    "bcp": ("#004192", (188, 0, 640, 252), 0.62),
    "interbank": ("#00A24F", (0, 0, 4.83, 4.82), 0.42),
    "bbva": ("#001391", (0, 0, 600, 180), 0.74),
    "scotiabank": ("#EB0F19", (0.1, 0.1, 6.9, 10.3), 0.36),
    "banbif": ("#20A6FF", (0, 0, 88, 118), 0.40),
}
for name, (bg, (x, y, w, h), share) in ICONS.items():
    src = (d / "originales" / f"{name}.svg").read_text(encoding="utf-8")
    body = re.search(r"<svg\b[^>]*>(.*)</svg>", src, re.S).group(1)
    body = re.sub(r"<metadata.*?</metadata>", "", body, flags=re.S)
    body = re.sub(r"\s(?:inkscape|sodipodi):[\w-]+=\"[^\"]*\"", "", body)
    body = re.sub(r"<sodipodi:namedview.*?(/>|</sodipodi:namedview>)", "", body, flags=re.S)
    mw = 96 * share
    mh = mw * h / w
    if mh > 96 * 0.5:
        mh = 96 * 0.5
        mw = mh * w / h
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 96 96">'
        f'<style>.m path,.m polygon,.m rect,.m circle {{ fill: #fff !important; }}</style>'
        f'<circle cx="48" cy="48" r="48" fill="{bg}"/>'
        f'<svg class="m" x="{(96 - mw) / 2:.2f}" y="{(96 - mh) / 2:.2f}" width="{mw:.2f}" height="{mh:.2f}" '
        f'viewBox="{x} {y} {w} {h}" preserveAspectRatio="xMidYMid meet" overflow="hidden">{body}</svg></svg>'
    )
    (d / f"{name}.svg").write_text(svg, encoding="utf-8")
    print(name, round(mw), "x", round(mh))
