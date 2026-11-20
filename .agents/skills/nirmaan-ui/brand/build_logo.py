"""Draws the Nirmaan logo as a 1024 x 1024 PNG (square, well under 1 MB).

Run:  python logo/build_logo.py
Concept: a letter N laid on a five by five grid. Two solid pillars, and a diagonal of three
bricks that deepen in colour as the wall goes up. Camera framing corners sit around it,
because the product verifies a building through a phone camera.
"""
import os

import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "Nirmaan_Logo.png")
FONT = r"C:\Windows\Fonts\bahnschrift.ttf"

S = 1024
NAVY = "#0e1a2b"
PAPER = "#f4efe6"
BRICKS = ["#f2ab85", "#e67e4d", "#d4541f"]


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def tracked(page, font, s, cx, baseline, size, tracking, color, opacity=1.0):
    widths = [font.text_length(ch, fontsize=size) for ch in s]
    total = sum(widths) + tracking * (len(s) - 1)
    x = cx - total / 2
    for ch, w in zip(s, widths):
        page.insert_text((x, baseline), ch, fontname="bahn", fontfile=FONT, fontsize=size, color=rgb(color),
                         fill_opacity=opacity)
        x += w + tracking


def main(wordmark=True, out=OUT):
    doc = pymupdf.open()
    page = doc.new_page(width=S, height=S)
    page.draw_rect(pymupdf.Rect(0, 0, S, S), color=None, fill=rgb(NAVY))

    # faint blueprint grid
    for k in range(1, 16):
        v = k * 64
        page.draw_line((v, 0), (v, S), color=(1, 1, 1), width=1, stroke_opacity=0.035)
        page.draw_line((0, v), (S, v), color=(1, 1, 1), width=1, stroke_opacity=0.035)

    c, g = (92, 14) if wordmark else (112, 17)
    side = 5 * c + 4 * g
    x0 = (S - side) / 2
    y0 = 168 if wordmark else (S - side) / 2
    rad = 0.11

    # the two pillars
    for col in (0, 4):
        x = x0 + col * (c + g)
        page.draw_rect(pymupdf.Rect(x, y0, x + c, y0 + side), color=None, fill=rgb(PAPER), radius=rad)

    # the diagonal of bricks
    for i, colr in enumerate(BRICKS):
        x = x0 + (i + 1) * (c + g)
        y = y0 + (i + 1) * (c + g)
        page.draw_rect(pymupdf.Rect(x, y, x + c, y + c), color=None, fill=rgb(colr), radius=rad)

    # camera framing corners
    m, ln, wd = 50, 58, 7
    fx0, fy0, fx1, fy1 = x0 - m, y0 - m, x0 + side + m, y0 + side + m
    for (ax, ay, dx, dy) in ((fx0, fy0, 1, 1), (fx1, fy0, -1, 1), (fx0, fy1, 1, -1), (fx1, fy1, -1, -1)):
        page.draw_polyline([(ax + ln * dx, ay), (ax, ay), (ax, ay + ln * dy)], color=rgb(PAPER), width=wd,
                           stroke_opacity=0.42, lineCap=1, lineJoin=1)

    if wordmark:
        font = pymupdf.Font(fontfile=FONT)
        tracked(page, font, "NIRMAAN", S / 2, 872, 82, 26, PAPER)
        tracked(page, font, "AI SITE VERIFICATION", S / 2, 930, 25, 9.5, PAPER, opacity=0.6)

    page.get_pixmap(dpi=72, alpha=False).save(out)
    print("saved", out, os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    main()
    main(wordmark=False, out=OUT.replace(".png", "_Mark.png"))
