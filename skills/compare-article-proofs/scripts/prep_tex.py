"""Flatten a LaTeX document and write a normalized, segmented text version for diffing.

usage: python prep_tex.py MAIN.tex OUT_PREFIX [--map RULES.txt] [--aux FILE.aux ...]
                                              [--input-macro NAME=TEMPLATE]

Writes
  OUT_PREFIX.flat.tex   MAIN.tex with comments removed and every \\input/\\include expanded
                        recursively (number fragments end up inline). Read and grep this file
                        to see the source as TeX reads it.
  OUT_PREFIX.norm.txt   The same content normalized for comparison and split into segments:
                          @@@ SEGMENT frontmatter
                          @@@ SEGMENT body
                          @@@ SEGMENT float:table:<label or ordinal>
                          @@@ SEGMENT float:figure:<label or ordinal>
                          @@@ SEGMENT bibliography      (raw; not diffed)
                        One paragraph per line. Tables are written one row per line as
                        "ROW | cell | cell", with empty cells dropped.

The script works on author source and on publisher source alike. Markup that only one side
uses (e.g., \\tabref{x} against Table~\\ref{x}) is reconciled with a map file, a plain-text file
with one rule per line:

  PYTHON_REGEX ==> REPLACEMENT   ## note

The regex and the replacement are written exactly as Python's re.sub takes them (no extra
escaping; \\1 refers to the first group; the replacement may be empty). Lines starting with #
are comments. Rules are applied in order, with "." matching newlines, to the flattened document
body before the built-in normalization. They must only express markup equivalences; never use
them to hide a difference in content.

--aux FILE.aux (repeatable) replaces \\ref{label} by the number recorded for that label in the
aux file, and \\eqref{label} by "(number)". Pass the aux files of the compiled submitted version
when preparing either side: publishers often hard-code some cross-references as numbers.

--input-macro NAME=TEMPLATE registers a custom one-argument input macro, with #1 standing for
the argument (e.g., inputnumber=../results/numbers/#1.tex). Definitions of the form
\\newcommand{\\NAME}[1]{\\input{...#1...}} in the document are detected automatically.
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from texutil import flatten, match_brace, skip_ws, tex_chars, unwrap_macro  # noqa: E402

FLOAT_ENVS = ["table", "figure", "sidewaystable", "sidewaysfigure", "wraptable", "wrapfigure",
              "longtable", "xltabular"]
TABULAR_ENVS = ["tabular", "tabularx", "tabulary", "tabular*", "longtable", "xltabular", "array"]
# Environments whose \begin{..}[..]{..} and \end{..} are layout only (name -> braced args)
WRAPPER_ENVS = {
    "landscape": 0, "center": 0, "justify": 0, "flushleft": 0, "flushright": 0,
    "adjustbox": 1, "subfigure": 1, "subtable": 1, "minipage": 1, "threeparttable": 0,
    "tablenotes": 0, "singlespace": 0, "spacing": 1, "adjustwidth": 2, "small": 0,
    "footnotesize": 0, "scriptsize": 0,
}
# Commands that print nothing (name -> number of braced arguments dropped with the command)
LAYOUT_CMDS = {
    "clearpage": 0, "newpage": 0, "pagebreak": 0, "FloatBarrier": 0, "noindent": 0,
    "centering": 0, "raggedright": 0, "raggedleft": 0, "singlespacing": 0,
    "onehalfspacing": 0, "doublespacing": 0, "medskip": 0, "bigskip": 0, "smallskip": 0,
    "footnotesize": 0, "small": 0, "scriptsize": 0, "normalsize": 0, "tiny": 0,
    "large": 0, "Large": 0, "vspace": 1, "hspace": 1, "hfill": 0, "vfill": 0,
    "par": 0, "protect": 0, "relax": 0, "label": 1, "xlabel": 1, "phantomsection": 0,
    "maketitle": 0, "appendix": 0, "sloppy": 0, "linebreak": 0, "nolinebreak": 0,
    "allowbreak": 0, "displaystyle": 0, "textstyle": 0, "strut": 0, "null": 0,
    "nonumber": 0, "notag": 0, "justify": 0, "justifying": 0, "begingroup": 0, "endgroup": 0,
}
RULE_CMDS = {
    "toprule": 0, "midrule": 0, "bottomrule": 0, "hline": 0, "cline": 1, "hhline": 1,
    "addlinespace": 0, "endhead": 0, "endfirsthead": 0, "endfoot": 0, "endlastfoot": 0,
}
HEADINGS = r"\\(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)\*?(?![A-Za-z])"
LIST_BREAKS = r"\\item(?![A-Za-z])|\\(?:begin|end)\{(?:itemize|enumerate|description)\}"
CITE = re.compile(r"(\\[A-Za-z]*cite[A-Za-z]*\*?)\s*((?:\[[^\]]*\]\s*)*)\{([^{}]*)\}")
NEWLABEL = re.compile(r"\\newlabel\{([^{}]+)\}\{\{((?:[^{}]|\{[^{}]*\})*)\}")
REF = re.compile(r"\\(eqref|ref|autoref|cref|Cref)\*?\s*\{([^{},]+)\}")
MATH_ENVS = ["equation", "align", "alignat", "gather", "multline", "eqnarray", "flalign",
             "displaymath", "math"]
TEXT_IN_MATH = re.compile(
    r"\\(?:text|textrm|textit|textbf|textnormal|mbox|hbox|mathrm|operatorname)\s*\{")
# an optional argument that is a length, e.g. [-1em] or [2pt]; never a bracket holding content
DIM_OPT = r"(?:\s*\[\s*-?\d*\.?\d+\s*(?:pt|em|ex|cm|mm|in|bp|pc|sp)\s*\])?"


def read_rules(path):
    """Read a map file: one rule per line, 'REGEX ==> REPLACEMENT  ## note'. '#' starts a comment line."""
    rules = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if " ==>" not in line:
            sys.exit(f"error: {path} line {n}: expected 'REGEX ==> REPLACEMENT  ## note'")
        pattern, rest = line.split(" ==>", 1)
        repl, _, note = rest.partition("##")
        try:
            re.compile(pattern.strip())
        except re.error as e:
            sys.exit(f"error: {path} line {n}: bad regex ({e})")
        rules.append((pattern.strip(), repl.strip(), note.strip()))
    return rules


def apply_rules(text, rules, counts):
    for pattern, repl, note in rules:
        text, n = re.subn(pattern, repl, text, flags=re.S)
        counts.append((pattern, note, n))
    return text


def read_aux(paths):
    labels = {}
    for path in paths:
        for m in NEWLABEL.finditer(Path(path).read_text(encoding="utf-8", errors="replace")):
            if not m.group(1).startswith("sub@"):
                labels.setdefault(m.group(1), m.group(2))
    return labels


def resolve_refs(text, labels, missing):
    def repl(m):
        num = labels.get(m.group(2).strip())
        if num is None:
            missing.add(m.group(2).strip())
            return m.group(0)
        return "(%s)" % num if m.group(1) == "eqref" else num

    return REF.sub(repl, text)


def tidy_cites(text):
    """\\citep[a] [b]{k1, k2} -> \\citep[a][b]{k1,k2}, so key-list spacing is not a difference."""
    return CITE.sub(lambda m: m.group(1) + re.sub(r"\]\s+", "]", m.group(2)) + "{"
                    + re.sub(r"\s+", "", m.group(3)) + "}", text)


def drop_cmds(text, table):
    for name, nargs in table.items():
        if nargs == 0:
            text = re.sub(r"\\%s(?![A-Za-z@])\*?%s" % (re.escape(name), DIM_OPT), " ", text)
        else:
            text = unwrap_macro(text, name, nargs, keep=False)
    return text


def drop_wrappers(text):
    for name, nargs in WRAPPER_ENVS.items():
        tag = "BEGINWRAP" + re.sub(r"[^A-Za-z]", "", name)
        text = text.replace("\\begin{%s}" % name, "\\" + tag)
        text = unwrap_macro(text, tag, nargs, keep=False)
        text = text.replace("\\end{%s}" % name, " ")
    return text


def _squeeze(s):
    """Drop whitespace inside math, except inside \\text{..}-like arguments and after control words."""
    out, pos = [], 0
    for m in TEXT_IN_MATH.finditer(s):
        if m.start() < pos:
            continue
        e = match_brace(s, m.end() - 1)
        if e == -1:
            continue
        out.append(s[pos:m.end()])
        out.append(re.sub(r"\s+", "\x01", s[m.end():e].strip()))
        pos = e
    out.append(s[pos:])
    s = "".join(out)
    s = re.sub(r"(\\[A-Za-z]+)\s+(?=[A-Za-z])", "\\1\x01", s)
    s = re.sub(r"\s+", "", s)
    return s.replace("\x01", " ")


def _env(m):
    return m.group(1) + _squeeze(m.group(2)) + m.group(3)


def squeeze_display_math(text):
    for name in MATH_ENVS:
        n = re.escape(name)
        text = re.sub(r"(\\begin\{%s\*?\})(.*?)(\\end\{%s\*?\})" % (n, n), _env, text, flags=re.S)
    return re.sub(r"(\\\[)(.*?)(\\\])", _env, text, flags=re.S)


def squeeze_inline_math(par):
    par = re.sub(r"(\\\()(.*?)(\\\))", _env, par)
    return re.sub(r"(?<![\\$])(\$)([^$]+?)((?<!\\)\$)(?!\$)", _env, par)


def normalize_text(text):
    """Return the text as a list of normalized paragraphs (one string each)."""
    text = drop_wrappers(text)
    text = drop_cmds(text, LAYOUT_CMDS)
    text = re.sub(r"\\caption\*", r"\\caption", text)
    text = re.sub(r"\\includegraphics\s*\[[^\]]*\]", r"\\includegraphics", text)
    text = squeeze_display_math(text)
    text = tidy_cites(text)
    text = re.sub(r"(%s)" % HEADINGS, r"\n\n\1", text)  # each heading starts a paragraph
    text = re.sub(r"(%s)" % LIST_BREAKS, r"\n\n\1", text)  # so does each list item
    lines = []
    for p in re.split(r"\n\s*\n", text):
        p = re.sub(r"\s+", " ", p).strip()
        if not p:
            continue
        p = tex_chars(squeeze_inline_math(p))
        lines.append(re.sub(r"\s+", " ", p).strip())
    return lines


# ---------------------------------------------------------------------------
# Floats and tables
# ---------------------------------------------------------------------------

def find_env(text, names, start=0):
    """Find the first outermost \\begin{name}..\\end{name} for any name in names, honoring nesting.

    Returns (begin_index, content_start, content_end, end_index, name) or None.
    """
    alt = "|".join(re.escape(n) for n in names)
    tok = re.compile(r"\\(begin|end)\{(%s)(\*?)\}" % alt)
    m = tok.search(text, start)
    while m and m.group(1) != "begin":
        m = tok.search(text, m.end())
    if not m:
        return None
    depth = 1
    pos = m.end()
    while True:
        m2 = tok.search(text, pos)
        if not m2:
            return None
        depth += 1 if m2.group(1) == "begin" else -1
        pos = m2.end()
        if depth == 0:
            return (m.start(), m.end(), m2.start(), m2.end(), m.group(2) + m.group(3))


def skip_tabular_args(body, name):
    """body starts right after \\begin{name}; skip [pos], an optional width arg and the column spec."""
    i = 0
    n_groups = 2 if name.rstrip("*") in ("tabularx", "tabulary", "xltabular") or name.endswith("*") else 1
    for _ in range(n_groups):
        i = skip_ws(body, i)
        while i < len(body) and body[i] == "[":
            e = match_brace(body, i, "[", "]")
            if e == -1:
                break
            i = skip_ws(body, e)
        if i < len(body) and body[i] == "{":
            e = match_brace(body, i)
            if e == -1:
                break
            i = e
    return body[i:]


def table_rows(body):
    """Convert the content of a tabular to 'ROW | cell | cell' lines (empty cells dropped)."""
    alt = "|".join(re.escape(n) for n in TABULAR_ENVS)
    while True:  # nested tabulars: drop begin (with args) and end; each acts as a row break
        m = re.search(r"\\begin\{(%s)\}" % alt, body)
        if not m:
            break
        body = body[: m.start()] + " \\\\ " + skip_tabular_args(body[m.end():], m.group(1))
    body = re.sub(r"\\end\{(?:%s)\}" % alt, lambda m: " \\\\ ", body)
    body = re.sub(r"\\cmidrule\s*(?:\([^)]*\))?\s*\{[^{}]*\}", " ", body)
    body = unwrap_macro(body, "specialrule", 3, keep=False)
    body = unwrap_macro(body, "noalign", 1, keep=False)
    body = drop_cmds(body, RULE_CMDS)
    body = body.replace("\\tabularnewline", "\\\\")

    def flat_breaks(x):
        return re.sub(r"\\\\" + DIM_OPT, " ", x)

    body = unwrap_macro(body, "makecell", 0, keep=True, inner=flat_breaks)
    body = unwrap_macro(body, "shortstack", 0, keep=True, inner=flat_breaks)
    body = unwrap_macro(body, "multicolumn", 2, keep=True)
    body = unwrap_macro(body, "multirow", 2, keep=True)
    lines = []
    for row in re.split(r"\\\\" + DIM_OPT, body):
        out = []
        for c in re.split(r"(?<!\\)&", row):
            c = re.sub(r"\s+", " ", c.replace("{}", " ")).strip()
            while len(c) >= 2 and c[0] == "{" and match_brace(c, 0) == len(c):
                c = c[1:-1].strip()
            if c:
                out.append(c)
        if out:
            lines.append("ROW | " + " | ".join(out))
    return lines


def float_lines(content):
    """Return normalized lines for one float: text paragraphs and table rows, in order."""
    content = re.sub(r"^\s*\[[^\]]*\]", "", content)  # placement options
    lines = []
    pos = 0
    while True:
        hit = find_env(content, TABULAR_ENVS, pos)
        if not hit:
            break
        b, cs, ce, e, name = hit
        lines += normalize_text(content[pos:b])
        for row in table_rows(skip_tabular_args(content[cs:ce], name)):
            lines += normalize_text(row)
        pos = e
    lines += normalize_text(content[pos:])
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("main")
    ap.add_argument("out_prefix")
    ap.add_argument("--map")
    ap.add_argument("--input-macro", action="append", default=[])
    ap.add_argument("--aux", action="append", default=[])
    args = ap.parse_args()

    main_path = Path(args.main).resolve()
    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    macros = dict(x.split("=", 1) for x in args.input_macro)
    warnings, files = [], []
    flat = flatten(main_path, macros, warnings, files)
    flat_path = Path(str(out_prefix) + ".flat.tex")
    flat_path.write_text(flat, encoding="utf-8")

    # document body (plus the title block if it sits in the preamble)
    b = flat.find("\\begin{document}")
    if b == -1:
        body = flat
    else:
        pre = flat[:b]
        t = re.search(r"\\title(?![A-Za-z])", pre)
        body = (pre[t.start():] if t else "") + flat[b + len("\\begin{document}"):]
    body = body.replace("\\end{document}", "")

    rule_counts = []
    if args.map:
        body = apply_rules(body, read_rules(args.map), rule_counts)

    missing_labels = set()
    labels = read_aux(args.aux) if args.aux else {}
    if args.aux:
        body = resolve_refs(body, labels, missing_labels)

    # bibliography
    bib_parts = []
    for env in ("thebibliography", "bibwrite"):
        while True:
            hit = find_env(body, [env])
            if not hit:
                break
            bib_parts.append(body[hit[0]:hit[3]])
            body = body[:hit[0]] + "\n\n" + body[hit[3]:]
    body = re.sub(r"\\(?:bibliography|bibliographystyle|addbibresource)\s*\{[^{}]*\}", " ", body)
    body = re.sub(r"\\printbibliography(?:\s*\[[^\]]*\])?", " ", body)

    # floats
    floats = []
    counters = {}
    while True:
        hit = find_env(body, FLOAT_ENVS)
        if not hit:
            break
        bidx, cs, ce, eidx, name = hit
        content = body[cs:ce]
        kind = "figure" if "figure" in name else "table"
        counters[kind] = counters.get(kind, 0) + 1
        lab = re.search(r"\\x?label\s*\{([^{}]*)\}", content)
        ident = lab.group(1).strip() if lab else "#%02d" % counters[kind]
        if name.rstrip("*") in TABULAR_ENVS:  # a longtable outside any table environment
            lines = [x for row in table_rows(skip_tabular_args(content, name)) for x in normalize_text(row)]
        else:
            lines = float_lines(content)
        floats.append(("float:%s:%s" % (kind, ident), lines))
        body = body[:bidx] + "\n\n" + body[eidx:]

    segments = []
    hit = find_env(body, ["frontmatter"])
    if hit:
        segments.append(("frontmatter", normalize_text(body[hit[1]:hit[2]])))
        body = body[:hit[0]] + "\n\n" + body[hit[3]:]
    segments.append(("body", normalize_text(body)))
    segments += floats

    out = []
    for name, lines in segments:
        out.append("@@@ SEGMENT %s" % name)
        out += lines
    if bib_parts:
        out.append("@@@ SEGMENT bibliography")
        out += [ln for part in bib_parts for ln in part.splitlines() if ln.strip()]
    norm_path = Path(str(out_prefix) + ".norm.txt")
    norm_path.write_text("\n".join(out) + "\n", encoding="utf-8")

    print(f"Wrote {flat_path} ({flat.count(chr(10)) + 1} lines)")
    print(f"Wrote {norm_path} ({len(out)} lines)")
    print(f"files read: {len(files)}")
    print("segments:")
    for name, lines in segments:
        print(f"  {name}: {len(lines)} lines")
    if bib_parts:
        print(f"  bibliography: {sum(p.count(chr(10)) for p in bib_parts)} raw lines")
    if rule_counts:
        print("map rules (times applied | pattern | note):")
        for pat, note, n in rule_counts:
            print(f"  {n:5d} | {pat} | {note}")
    if args.aux:
        print(f"labels read from aux: {len(labels)}; references left unresolved: {len(missing_labels)}")
        if missing_labels:
            print("  unresolved: " + ", ".join(sorted(missing_labels)))
    for w in warnings:
        print("WARNING:", w)


if __name__ == "__main__":
    main()
