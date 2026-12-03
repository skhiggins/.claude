"""Report whether a PDF has a text layer and render its pages to PNG files for visual checks.

usage: python render_pages.py FILE.pdf OUT_DIR [--pages 1-5,8] [--dpi 150] [--tiles RxC]
                              [--tile-dpi 250] [--info]

Always prints, for every page, the number of characters in the text layer and the pixel size of
the largest embedded image, and a one-line verdict: "text layer" or "image only".

Unless --info is given, each selected page is written as OUT_DIR/<stem>_pNNN.png at --dpi.
With --tiles RxC (e.g., 2x2, or 3x1 for three horizontal bands) each page is also cut into R
rows by C columns of overlapping tiles rendered at --tile-dpi, written as
OUT_DIR/<stem>_pNNN_rXcY.png. Use tiles to read small print (table cells, subscripts,
footnotes, reference lists): a full page viewed as one image is too coarse for that.

For an image-only PDF, rendering above the resolution of the embedded page image adds no
detail; the tiles are then enlargements of that image, and print that is illegible in them
cannot be checked from this PDF.
"""

import argparse
import sys
from pathlib import Path

import fitz


def parse_pages(spec, n):
    if not spec:
        return list(range(1, n + 1))
    pages = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            pages += list(range(int(a), int(b) + 1))
        elif part:
            pages.append(int(part))
    return [p for p in pages if 1 <= p <= n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out_dir")
    ap.add_argument("--pages")
    ap.add_argument("--dpi", type=int, default=150)
    ap.add_argument("--tiles")
    ap.add_argument("--tile-dpi", type=int, default=250)
    ap.add_argument("--info", action="store_true")
    args = ap.parse_args()

    pdf = Path(args.pdf)
    doc = fitz.open(pdf)
    n = len(doc)
    chars = []
    for i, page in enumerate(doc, 1):
        c = len(page.get_text("text").strip())
        best = (0, 0)
        for img in page.get_images(full=True):
            rects = page.get_image_rects(img[0])
            visible = any(r.intersects(page.rect) for r in rects)
            if visible and img[2] * img[3] > best[0] * best[1]:
                best = (img[2], img[3])
        chars.append(c)
        img_note = ""
        if best != (0, 0):
            native = round(best[0] / (page.rect.width / 72))
            img_note = f"; largest image {best[0]}x{best[1]} px (about {native} dpi over the page)"
        print(f"page {i}: {c} characters in text layer{img_note}")
    with_text = sum(1 for c in chars if c >= 200)
    if with_text >= 0.8 * n:
        verdict = "text layer"
    elif with_text == 0:
        verdict = "image only (no text layer)"
    else:
        verdict = f"mixed ({with_text} of {n} pages have a text layer)"
    print(f"pages: {n}; verdict: {verdict}")
    if args.info:
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in pdf.stem)
    rows = cols = 0
    if args.tiles:
        try:
            rows, cols = (int(x) for x in args.tiles.lower().split("x"))
        except ValueError:
            sys.exit("error: --tiles takes RxC, e.g. 2x2")
    written = 0
    for p in parse_pages(args.pages, n):
        page = doc[p - 1]
        page.get_pixmap(dpi=args.dpi).save(out_dir / f"{stem}_p{p:03d}.png")
        written += 1
        if rows:
            r = page.rect
            th, tw = r.height / rows, r.width / cols
            oy, ox = 0.06 * th, 0.06 * tw  # overlap so no line is cut in every tile
            for i in range(rows):
                for j in range(cols):
                    clip = fitz.Rect(
                        max(r.x0, r.x0 + j * tw - ox), max(r.y0, r.y0 + i * th - oy),
                        min(r.x1, r.x0 + (j + 1) * tw + ox), min(r.y1, r.y0 + (i + 1) * th + oy))
                    page.get_pixmap(dpi=args.tile_dpi, clip=clip).save(
                        out_dir / f"{stem}_p{p:03d}_r{i + 1}c{j + 1}.png")
                    written += 1
    print(f"wrote {written} PNG files to {out_dir}")


if __name__ == "__main__":
    main()
