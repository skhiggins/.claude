"""Flatten a LaTeX document: expand every \\input / \\include / \\subfile recursively (in
document order) and remove everything that LaTeX does not compile (comments, `comment`
environments, \\iffalse ... \\fi blocks), so that the result is the text of the paper as
compiled, in one file.

Usage:
    python flatten_tex.py ROOT.tex [--out FILE]

With no --out, the flattened file is written to <project>/.claude/web/<stem>_flat.tex,
where <project> is the folder that contains ROOT.tex. A summary (files included, missing
files, line and character counts) is printed to stdout.

Comment handling follows TeX: text from an unescaped % to the end of the line is dropped
together with the line break and the next line's leading whitespace, so a number fragment
such as `146,036%` followed by a newline is inlined with no trailing space, while a
fragment that ends in a bare newline is inlined with the space that LaTeX would print.
A % inside \\url{...}, \\href{...}{...}, or \\nolinkurl{...} is not a comment.

Includes are resolved relative to the root file's folder first (as LaTeX does), then
relative to the including file's folder. The identical copy of this file lives in the
`paper-to-markdown` and `paper-web-details` skills; change both together.
"""

import argparse
import re
import sys
from pathlib import Path

INPUT_RE = re.compile(r"\\(input|include|subfile)\s*\{([^}#]+)\}")
URL_RE = re.compile(r"\\(?:url|nolinkurl|href)\s*\{[^}]*\}")
COMMENT_ENV_RE = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.S)
IFFALSE_RE = re.compile(r"\\iffalse(?![a-zA-Z]).*?\\fi(?![a-zA-Z])", re.S)
MAX_DEPTH = 30


def _comment_start(line):
    """Index of the first % that starts a comment, or -1."""
    masked = URL_RE.sub(lambda m: "\0" * len(m.group(0)), line)
    i = 0
    while True:
        j = masked.find("%", i)
        if j == -1:
            return -1
        k, slashes = j - 1, 0
        while k >= 0 and masked[k] == "\\":
            slashes += 1
            k -= 1
        if slashes % 2 == 0:
            return j
        i = j + 1


def strip_comments(text):
    """Remove comments the way TeX reads them, then comment environments and \\iffalse blocks."""
    out = []
    join_next = False
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    last = len(lines) - 1
    for k, line in enumerate(lines):
        if join_next:
            line = line.lstrip()
            join_next = False
        j = _comment_start(line)
        if j == -1:
            # the piece after the file's final newline is not a line of its own
            out.append(line if k == last else line + "\n")
        else:
            out.append(line[:j])  # no newline: the % swallows the line break
            join_next = True
    text = "".join(out)
    text = COMMENT_ENV_RE.sub("", text)
    text = IFFALSE_RE.sub("", text)
    return text


def _resolve(target, root_dir, including_dir):
    target = target.strip()
    candidates = []
    for base in (root_dir, including_dir):
        candidates.append(base / target)
        if not target.lower().endswith(".tex"):
            candidates.append(base / (target + ".tex"))
    for c in candidates:
        if c.is_file():
            return c
    return None


def flatten(root, summary=None):
    """Return the flattened text of `root` (a Path). `summary` (a dict) collects
    'files' (list of [relative path, times included]), and 'missing' (list of
    (including file, target))."""
    root = Path(root).resolve()
    root_dir = root.parent
    if summary is None:
        summary = {}
    summary.setdefault("files", {})
    summary.setdefault("missing", [])
    summary.setdefault("order", [])

    def rel(p):
        try:
            return p.relative_to(root_dir).as_posix()
        except ValueError:
            return p.as_posix()

    def expand(path, stack):
        name = rel(path)
        if name not in summary["files"]:
            summary["files"][name] = 0
            summary["order"].append(name)
        summary["files"][name] += 1
        try:
            raw = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raw = path.read_text(encoding="latin-1")
        text = strip_comments(raw)

        def repl(m):
            target = m.group(2)
            found = _resolve(target, root_dir, path.parent)
            if found is None:
                summary["missing"].append((name, target))
                return m.group(0)
            if found in stack or len(stack) >= MAX_DEPTH:
                summary["missing"].append((name, target + " (circular or too deep)"))
                return ""
            return expand(found, stack + [found])

        return INPUT_RE.sub(repl, text)

    return expand(root, [root])


def default_out_dir(root):
    return Path(root).resolve().parent / ".claude" / "web"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out")
    args = ap.parse_args()
    root = Path(args.root)
    if not root.is_file():
        sys.exit(f"ERROR: {root} not found")
    summary = {}
    text = flatten(root, summary)
    out = Path(args.out) if args.out else default_out_dir(root) / f"{root.stem}_flat.tex"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"Flattened file: {out}")
    print(f"Lines: {text.count(chr(10)) + 1}; characters: {len(text)}")
    print(f"Files included: {len(summary['order'])} (root plus {len(summary['order']) - 1} inputs)")
    if summary["missing"]:
        print(f"MISSING INPUTS ({len(summary['missing'])}):")
        for src, target in summary["missing"]:
            print(f"  {target}  (included from {src})")
    else:
        print("Missing inputs: none")


if __name__ == "__main__":
    main()
