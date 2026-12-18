"""Bisect an exhibit's adjustbox width so its note fits on the caption's PDF page.

Used by /make-exhibit-onepage (see .claude/skills and the user-level skill of the
same name). Edits ONLY the width number on one line of a paper-side tex file,
recompiles with single pdflatex passes, and checks via pdftotext whether the
note-end string lands on the caption's page.

Usage (run from the paper/ directory):
  python bisect_exhibit_width.py --tex FILE --line N --root JOBNAME \
      --caption "Caption text" --end "note end string" \
      [--floor 0.5] [--coarse 0.70,0.65,0.60,0.55,0.50]

The targeted line must contain width=<number>\\textwidth (with or without
"max "). The script finishes at the LARGEST width (0.01 grid) that fits, or
restores the original width if even the floor spills.
"""
import argparse
import re
import subprocess
import sys

WIDTH_RE = re.compile(r"((?:max )?width=)([0-9.]+)(\\textwidth)")


def read_lines(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.readlines()


def get_width(path, line_no):
    m = WIDTH_RE.search(read_lines(path)[line_no - 1])
    if not m:
        sys.exit(f"no width=...\\textwidth on {path}:{line_no}")
    return float(m.group(2))


def set_width(path, line_no, w):
    lines = read_lines(path)
    lines[line_no - 1] = WIDTH_RE.sub(lambda m: f"{m.group(1)}{w:g}{m.group(3)}",
                                      lines[line_no - 1])
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.writelines(lines)


def compile_once(root):
    r = subprocess.run(["pdflatex", "-synctex=1", "-interaction=nonstopmode",
                        root + ".tex"], capture_output=True, text=True)
    log = open(root + ".log", encoding="latin-1").read()
    if "\n!" in log or log.startswith("!"):
        sys.exit("compile error; stopping (check the log)")


def pages(root):
    txt = subprocess.run(["pdftotext", "-q", root + ".pdf", "-"],
                         capture_output=True, text=True,
                         encoding="utf-8", errors="replace").stdout
    return txt.split("\f")


def fits(root, caption, end):
    for pg in pages(root):
        if caption in pg:
            return end in pg
    sys.exit(f"caption not found in PDF: {caption!r}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tex", required=True)
    ap.add_argument("--line", type=int, required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--caption", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--floor", type=float, default=0.5)
    ap.add_argument("--coarse", default="")
    a = ap.parse_args()

    orig = get_width(a.tex, a.line)
    print(f"original width: {orig}")
    coarse = ([float(x) for x in a.coarse.split(",")] if a.coarse else
              [round(orig - 0.1 * k, 2) for k in range(1, 8)])
    coarse = [w for w in coarse if w >= a.floor]
    if a.floor not in coarse:
        coarse.append(a.floor)

    # Compile first so the initial check runs against a PDF that matches the
    # current tex (the PDF on disk may be stale, e.g. compiled under different
    # widths or \enlargethispage settings), then confirm the current width spills.
    compile_once(a.root)
    if fits(a.root, a.caption, a.end):
        print(f"already fits at {orig}; nothing to do")
        return

    lo = None  # largest width known to fit
    hi = orig  # smallest width known to spill
    for w in coarse:
        set_width(a.tex, a.line, w)
        compile_once(a.root)
        ok = fits(a.root, a.caption, a.end)
        print(f"try {w}: {'fits' if ok else 'spills'}")
        if ok:
            lo = w
            break
        hi = w
    if lo is None:
        set_width(a.tex, a.line, orig)
        compile_once(a.root)
        print(f"UNFIXABLE by scaling at floor {a.floor}; restored {orig}")
        return

    while round(hi - lo, 3) > 0.011:
        mid = round((hi + lo) / 2, 2)
        if mid in (lo, hi):
            break
        set_width(a.tex, a.line, mid)
        compile_once(a.root)
        ok = fits(a.root, a.caption, a.end)
        print(f"try {mid}: {'fits' if ok else 'spills'}")
        if ok:
            lo = mid
        else:
            hi = mid

    set_width(a.tex, a.line, lo)
    compile_once(a.root)
    if not fits(a.root, a.caption, a.end):
        sys.exit(f"inconsistent result at {lo}; check manually")
    print(f"FINAL width: {lo} (was {orig})")
    print("NOTE: text-based check only. Before reporting this as fitting, render the")
    print("page (pdftoppm -png) and INSPECT it, and cross-check the ink floor with")
    print("gswin64c -sDEVICE=bbox vs neighboring pages (see SKILL.md). An oversized")
    print("unbreakable block can pass the text check while visibly overrunning the page.")


if __name__ == "__main__":
    main()
