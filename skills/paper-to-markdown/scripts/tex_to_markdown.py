"""Convert a LaTeX paper (a root .tex file plus everything it \\input's, recursively) into
one Markdown file that text-based tools can read in full.

Usage:
    python tex_to_markdown.py ROOT.tex [--out-dir DIR] [--status "TEXT"] [--version-note "TEXT"]
                              [--pdf-url URL] [--pandoc PATH] [--no-aux] [--no-citeproc]

Outputs (default folder: <folder of ROOT.tex>/.claude/web/):
    <stem>.md           the paper in Markdown
    <stem>_flat.tex     the flattened LaTeX (inputs expanded, comments removed)
    <stem>_pandoc.tex   the pre-processed LaTeX that was given to pandoc (for debugging)

What the script does before calling pandoc:
  - flattens the document (flatten_tex.py);
  - reads <stem>.aux (and the .aux of any \\externaldocument) and replaces every \\ref,
    \\eqref, \\autoref, \\cref with the number LaTeX printed, so numbering matches the PDF;
  - numbers section headings (from the .aux when the heading has a label, otherwise by
    counting), including appendix letters;
  - rewrites figure and table floats as a bold "Table N: caption" line followed by the
    float's content and notes; images are replaced by "[Image omitted: file name]" (the
    file's base name only, without folders);
  - simplifies table markup (column specifications, \\cmidrule, \\makecell, longtable
    headers) so that pandoc can parse the tables;
  - appends the equation number to labeled equations;
  - moves title, authors, abstract, and the \\thanks note into the body.
Citations are rendered by pandoc --citeproc from the .bib file(s) named in the preamble.

The script never modifies the paper's files. It prints a summary of problems (missing
inputs, unresolved references, citation warnings, LaTeX commands left in the output).
"""

import argparse
import re
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flatten_tex import flatten, strip_comments, default_out_dir  # noqa: E402

PANDOC_CANDIDATES = [
    r"C:\Program Files\Pandoc\pandoc.exe",
    r"C:\Program Files\RStudio\resources\app\bin\quarto\bin\tools\pandoc.exe",
    r"C:\Program Files\Quarto\bin\tools\pandoc.exe",
    r"C:\Program Files\RStudio\bin\quarto\bin\tools\pandoc.exe",
    "/usr/local/bin/pandoc",
    "/opt/homebrew/bin/pandoc",
    "/Applications/RStudio.app/Contents/Resources/app/quarto/bin/tools/pandoc",
]

KIND_NAMES = {
    "table": "Table", "figure": "Figure", "subfigure": "Figure", "subtable": "Table",
    "section": "Section", "subsection": "Section", "subsubsection": "Section",
    "appendix": "Appendix", "equation": "Equation", "AMS": "Equation",
    "theorem": "Theorem", "lemma": "Lemma", "proposition": "Proposition",
    "Hfootnote": "Footnote", "footnote": "Footnote",
}

TABLE_ENVS = ["xltabular", "longtable", "ltxtable", "tabularx", "tabulary", "tabular*", "tabular"]
WIDTH_ARG_ENVS = {"xltabular", "tabularx", "tabulary", "tabular*", "ltxtable"}
LONG_ENVS = {"xltabular", "longtable", "ltxtable"}
MATH_ENVS = ["equation", "align", "gather", "multline", "alignat", "flalign", "eqnarray"]
UNWRAP_ENVS_NOARG = ["landscape", "center", "singlespace", "onehalfspace", "doublespace", "refsection",
                     "threeparttable", "flushleft", "flushright", "sloppypar", "samepage", "tablenotes"]
# commands removed outright (name -> number of brace arguments that are removed with it)
DROP_COMMANDS = {
    "maketitle": 0, "thispagestyle": 1, "pagestyle": 1, "clearpage": 0, "newpage": 0, "pagebreak": 0,
    "cleardoublepage": 0, "singlespacing": 0, "onehalfspacing": 0, "doublespacing": 0, "justify": 0,
    "justifying": 0, "centering": 0, "raggedright": 0, "raggedleft": 0, "RaggedRight": 0, "noindent": 0,
    "hfill": 0, "vfill": 0, "vspace": 1, "hspace": 1, "FloatBarrier": 0, "addtocounter": 2,
    "setcounter": 2, "counterwithin": 2, "counterwithout": 2, "allowbreak": 0, "begingroup": 0,
    "endgroup": 0, "phantomsection": 0, "tiny": 0, "scriptsize": 0, "footnotesize": 0, "small": 0,
    "normalsize": 0, "large": 0, "Large": 0, "LARGE": 0, "huge": 0, "Huge": 0, "bigskip": 0,
    "medskip": 0, "smallskip": 0, "tableofcontents": 0, "listoffigures": 0, "listoftables": 0,
    "setlength": 2, "addtolength": 2, "renewcommand": 2, "captionsetup": 1, "linespread": 1,
    "selectfont": 0, "sloppy": 0, "appendixpage": 0, "addcontentsline": 3, "protect": 0,
    "arraybackslash": 0, "tabularnewline": 0, "nopagebreak": 0, "newline": 0, "par": 0,
    "addlinespace": 0, "specialrule": 3, "cmidrule": 1, "cline": 1, "morecmidrules": 0,
    "endfirsthead": 0, "endhead": 0, "endfoot": 0, "endlastfoot": 0, "nonumber": 0, "notag": 0,
    "printbibliography": 0, "bibliography": 1, "bibliographystyle": 1, "externaldocument": 1,
}
KEEP_NEWLINE_PAR = {"par", "newline"}
NO_SPACE = {"allowbreak", "protect", "arraybackslash"}


# ----------------------------------------------------------------------------- parsing helpers

def balanced(text, i):
    """text[i] must be '{'. Return the index just after the matching '}'."""
    depth = 0
    k = i
    n = len(text)
    while k < n:
        c = text[k]
        if c == "\\":
            k += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return k + 1
        k += 1
    return n


def skip_ws(text, i):
    while i < len(text) and text[i] in " \t\n":
        i += 1
    return i


def read_arg(text, i):
    """Read a {...} argument starting at or after i (whitespace skipped).
    Return (content, end index) or (None, i) if there is no brace."""
    j = skip_ws(text, i)
    if j < len(text) and text[j] == "{":
        e = balanced(text, j)
        return text[j + 1:e - 1], e
    return None, i


def read_opt(text, i):
    """Read a [...] optional argument at or after i. Return (content, end) or (None, i)."""
    j = skip_ws(text, i)
    if j < len(text) and text[j] == "[":
        depth, k = 0, j
        while k < len(text):
            c = text[k]
            if c == "\\":
                k += 2
                continue
            if c == "{":
                k = balanced(text, k)
                continue
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    return text[j + 1:k], k + 1
            k += 1
    return None, i


def find_command(text, name, start=0):
    """Yield match objects for \\name not followed by a letter."""
    return re.finditer(r"\\" + re.escape(name) + r"(?![a-zA-Z@])", text[start:] if start else text)


def extract_command_arg(text, name):
    """Find the first \\name[opt]{arg}. Return (arg, start, end) or (None, -1, -1)."""
    for m in find_command(text, name):
        i = m.end()
        if i < len(text) and text[i] == "*":
            i += 1
        _, i = read_opt(text, i)
        arg, e = read_arg(text, i)
        if arg is not None:
            return arg, m.start(), e
    return None, -1, -1


def tex_escape_path(p):
    return re.sub(r"([_%#&$])", r"\\\1", p)


# ----------------------------------------------------------------------------- .aux labels

def clean_number(s):
    s = re.sub(r"\\(relax|protect|hbox|mbox|textup|normalfont|rmfamily|upshape)(?![a-zA-Z])", "", s)
    s = s.replace("{", "").replace("}", "")
    return s.strip()


def parse_aux(path, labels):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    n = 0
    for m in re.finditer(r"\\newlabel\{([^}]+)\}\{", text):
        name = m.group(1)
        if name.endswith("@cref"):
            continue
        i = m.end() - 1
        e = balanced(text, i)
        inner = text[i + 1:e - 1]
        fields, j = [], 0
        while j < len(inner):
            if inner[j] == "{":
                e2 = balanced(inner, j)
                fields.append(inner[j + 1:e2 - 1])
                j = e2
            else:
                j += 1
        if not fields:
            continue
        num = clean_number(fields[0])
        page = fields[1] if len(fields) > 1 else ""
        anchor = fields[3] if len(fields) > 3 else ""
        kind = anchor.split(".")[0] if anchor else ""
        if name not in labels:
            labels[name] = {"num": num, "page": page, "kind": kind}
            n += 1
    return n


# ----------------------------------------------------------------------------- preamble

def collect_macros(preamble):
    """Return the simple macro definitions from the preamble that pandoc should see."""
    out = []
    for m in re.finditer(r"\\(newcommand|providecommand|DeclareRobustCommand|DeclareMathOperator)\*?", preamble):
        i = m.end()
        j = skip_ws(preamble, i)
        if j >= len(preamble):
            continue
        if preamble[j] == "{":
            e = balanced(preamble, j)
        elif preamble[j] == "\\":
            mm = re.match(r"\\[a-zA-Z@]+", preamble[j:])
            if not mm:
                continue
            e = j + mm.end()
        else:
            continue
        name = preamble[j:e]
        if "@" in name:
            continue
        _, e = read_opt(preamble, e)
        _, e = read_opt(preamble, e)
        body, e2 = read_arg(preamble, e)
        if body is None:
            continue
        if "@" in body:
            continue
        out.append(preamble[m.start():e2])
    for m in re.finditer(r"\\newtheorem\*?\{[^}]*\}(\[[^\]]*\])?\{[^}]*\}(\[[^\]]*\])?", preamble):
        out.append(m.group(0))
    return "\n".join(out)


def bib_files(preamble, body, root_dir):
    names = []
    for src in (preamble, body):
        for m in re.finditer(r"\\addbibresource(?:\[[^\]]*\])?\{([^}]+)\}", src):
            names.append(m.group(1).strip())
        for m in re.finditer(r"\\bibliography\{([^}]+)\}", src):
            names.extend(x.strip() for x in m.group(1).split(","))
    found, missing = [], []
    for nme in names:
        cands = [root_dir / nme, root_dir / (nme + ".bib")]
        hit = next((c for c in cands if c.is_file()), None)
        if hit is not None:
            if hit not in found:
                found.append(hit)
        else:
            missing.append(nme)
    return found, missing


def split_authors(author_arg):
    """Return (list of author strings, thanks text)."""
    thanks_parts = []
    while True:
        m = re.search(r"\\thanks(?![a-zA-Z])", author_arg)
        if not m:
            break
        arg, e = read_arg(author_arg, m.end())
        if arg is None:
            break
        thanks_parts.append(arg.strip())
        author_arg = author_arg[:m.start()] + author_arg[e:]
    authors = []
    for part in re.split(r"\\and(?![a-zA-Z])|\\AND(?![a-zA-Z])", author_arg):
        first = re.split(r"\\\\", part)[0]
        first = re.sub(r"\s+", " ", first).strip()
        if first:
            authors.append(first)
    return authors, "\n\n".join(thanks_parts)


# ----------------------------------------------------------------------------- body transforms

def drop_commands(text, names=None):
    names = DROP_COMMANDS if names is None else names
    pattern = re.compile(r"\\(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")(?![a-zA-Z@])\*?")
    out, pos = [], 0
    for m in pattern.finditer(text):
        if m.start() < pos:
            continue
        name = m.group(1)
        e = m.end()
        _, e = read_opt(text, e)
        if name == "cmidrule":
            mm = re.match(r"\s*\([^)]*\)", text[e:])
            if mm:
                e += mm.end()
        for _ in range(names[name]):
            arg, e2 = read_arg(text, e)
            if arg is None:
                # \renewcommand\name{...}, \setlength\name{...}
                mm = re.match(r"\s*\\[a-zA-Z@]+", text[e:])
                if mm:
                    e2 = e + mm.end()
                else:
                    break
            e = e2
        out.append(text[pos:m.start()])
        out.append("\n\n" if name in KEEP_NEWLINE_PAR else ("" if name in NO_SPACE else " "))
        if name in NO_SPACE:
            while e < len(text) and text[e] in " \t":   # TeX skips the spaces after a command name
                e += 1
        pos = e
    out.append(text[pos:])
    return "".join(out)


def unwrap_envs(text):
    for env in UNWRAP_ENVS_NOARG:
        text = re.sub(r"\\begin\{" + env + r"\}(\[[^\]]*\])?", "\n", text)
        text = re.sub(r"\\end\{" + env + r"\}", "\n", text)
    # environments with one mandatory argument
    for env in ("adjustbox", "spacing", "adjustwidth", "minipage", "resizebox"):
        pattern = re.compile(r"\\begin\{" + env + r"\}")
        out, pos = [], 0
        for m in pattern.finditer(text):
            e = m.end()
            _, e = read_opt(text, e)
            nargs = 2 if env == "adjustwidth" else 1
            for _ in range(nargs):
                _, e = read_arg(text, e)
            out.append(text[pos:m.start()])
            out.append("\n")
            pos = e
        out.append(text[pos:])
        text = "".join(out)
        text = re.sub(r"\\end\{" + env + r"\}", "\n", text)
    return text


def unwrap_command(text, name, nskip, keep_index):
    """Replace \\name{a}{b}... (with optional [..] first) by its keep_index-th argument."""
    pattern = re.compile(r"\\" + name + r"(?![a-zA-Z])\*?")
    while True:
        m = pattern.search(text)
        if not m:
            return text
        e = m.end()
        _, e = read_opt(text, e)
        args = []
        for _ in range(nskip):
            _, e = read_opt(text, e)
            arg, e2 = read_arg(text, e)
            if arg is None:
                break
            args.append(arg)
            e = e2
        keep = args[keep_index] if len(args) > keep_index else ""
        if name == "makecell":
            keep = re.sub(r"\\\\(\[[^\]]*\])?", " ", keep)
        text = text[:m.start()] + keep + text[e:]


def normalize_colspec(spec):
    out, i, n = [], 0, len(spec)
    while i < n:
        c = spec[i]
        if c in ">!<@":
            j = skip_ws(spec, i + 1)
            i = balanced(spec, j) if j < n and spec[j] == "{" else j
        elif c == "*":
            cnt, e = read_arg(spec, i + 1)
            sub, e2 = read_arg(spec, e)
            try:
                out.append(normalize_colspec(sub or "") * int((cnt or "1").strip()))
            except ValueError:
                out.append(normalize_colspec(sub or ""))
            i = e2
        elif c in "lcr":
            out.append(c)
            i += 1
        elif c in "pmbwW":
            j = i + 1
            for _ in range(2 if c in "wW" else 1):
                _, j = read_arg(spec, j)
            out.append("l")
            i = max(j, i + 1)
        elif c in "SsDd":
            j = i + 1
            _, j = read_opt(spec, j)
            if c in "Dd":
                for _ in range(3):
                    _, j = read_arg(spec, j)
            elif c in "Ss":
                arg, j2 = read_arg(spec, j)
                if arg is not None and skip_ws(spec, j) == j:
                    j = j2
            out.append("c")
            i = max(j, i + 1)
        elif c in "XYLJ":
            out.append("l")
            i += 1
        elif c in "CR":
            out.append("c" if c == "C" else "r")
            i += 1
        elif c.isalpha():
            out.append("l")
            i += 1
        else:
            i += 1
    return "".join(out)


class Converter:
    def __init__(self, labels, use_aux):
        self.labels = labels
        self.use_aux = use_aux
        self.unresolved = Counter()
        self.unnumbered_floats = []
        self.images = 0
        self.floats = Counter()

    # -- numbers
    def num(self, label):
        label = label.strip()
        if label in self.labels and self.labels[label]["num"]:
            return self.labels[label]["num"]
        self.unresolved[label] += 1
        return None

    def header(self, kind, label, caption):
        caption = re.sub(r"\\label\{[^}]*\}", "", caption or "").strip()
        number = None
        if label and label.strip() in self.labels:
            number = self.labels[label.strip()]["num"]
        self.floats[kind] += 1
        if number:
            title = f"{kind} {number}: {caption}"
        else:
            self.unnumbered_floats.append((kind, label or "(no label)", caption[:60]))
            title = f"{kind}: {caption}"
        return "\n\n\\textbf{" + title + "}\n\n"

    # -- tables
    def tables(self, text):
        for env in TABLE_ENVS:
            begin = "\\begin{" + env + "}"
            end = "\\end{" + env + "}"
            out, pos = [], 0
            while True:
                i = text.find(begin, pos)
                if i == -1:
                    break
                e = i + len(begin)
                _, e = read_opt(text, e)
                if env in WIDTH_ARG_ENVS:
                    _, e = read_arg(text, e)
                _, e = read_opt(text, e)
                spec, e = read_arg(text, e)
                j = text.find(end, e)
                if spec is None or j == -1:
                    out.append(text[pos:e])
                    pos = e
                    continue
                content = text[e:j]
                pre = ""
                if env in LONG_ENVS:
                    content, pre = self.long_table(content)
                content = self.table_content(content)
                out.append(text[pos:i])
                out.append(pre + "\\begin{tabular}{" + normalize_colspec(spec) + "}\n" + content + "\n\\end{tabular}\n")
                pos = j + len(end)
            out.append(text[pos:])
            text = "".join(out)
            if env != "tabular":
                # protect converted tables from being matched again as the plain `tabular` env
                pass
        return text

    def long_table(self, content):
        caption, cs, ce = extract_command_arg(content, "caption")
        pre = ""
        if caption is not None:
            rest = content[:cs] + content[ce:]
            lab = re.search(r"\\label\{([^}]*)\}", caption) or re.search(r"\\label\{([^}]*)\}", rest)
            label = lab.group(1) if lab else None
            content = re.sub(r"\\label\{[^}]*\}", "", rest, count=1) if lab else rest
            # the caption line of a longtable ends with \\ ; drop a leading row break
            content = re.sub(r"^\s*\\\\(\[[^\]]*\])?", "", content)
            pre = self.header("Table", label, caption)
        markers = [m for m in re.finditer(r"\\(endfirsthead|endhead|endfoot|endlastfoot)(?![a-zA-Z])", content)]
        if markers:
            first = next((m for m in markers if m.group(1) == "endfirsthead"), markers[0])
            head = content[:first.start()]
            body = content[markers[-1].end():]
            content = head + body
            if "\\bottomrule" not in body and "\\hline" not in body[-200:]:
                content = content.rstrip() + "\n\\bottomrule\n"
        return content, pre

    def table_content(self, content):
        content = unwrap_command(content, "makecell", 1, 0)
        content = unwrap_command(content, "multirow", 3, 2)
        content = unwrap_command(content, "rotatebox", 2, 1)
        content = re.sub(r"\\sym\{([^}]*)\}", r"$^{\1}$", content)
        content = re.sub(r"\\(num|SI|tablenum)(\[[^\]]*\])?\{([^}]*)\}", r"\3", content)
        content = drop_commands(content, {k: DROP_COMMANDS[k] for k in (
            "cmidrule", "cline", "addlinespace", "specialrule", "morecmidrules", "arraybackslash",
            "centering", "raggedright", "raggedleft", "noindent", "hfill", "vspace", "hspace",
            "footnotesize", "small", "scriptsize", "tiny", "normalsize", "large")})
        content = re.sub(r"\\\\\s*\[[^\]]*\]", r"\\\\", content)       # \\[-1em] -> \\
        content = re.sub(r"\\(hline|toprule|midrule|bottomrule)\s*\[[^\]]*\]", r"\\\1", content)
        content = re.sub(r"\\(endfirsthead|endhead|endfoot|endlastfoot)(?![a-zA-Z])", "", content)
        content = re.sub(r"\n[ \t]*(?=\n)", "", content)               # no blank lines inside a table
        return content.strip()

    # -- floats
    def images_to_text(self, text):
        pattern = re.compile(r"\\includegraphics(?![a-zA-Z])\*?")
        out, pos = [], 0
        for m in pattern.finditer(text):
            e = m.end()
            _, e = read_opt(text, e)
            path, e2 = read_arg(text, e)
            if path is None:
                continue
            self.images += 1
            out.append(text[pos:m.start()])
            basename = path.strip().replace("\\", "/").rstrip("/").split("/")[-1]   # file name only, no folders
            out.append("\n\n\\emph{[Image omitted: " + tex_escape_path(basename) + "]}\n\n")
            pos = e2
        out.append(text[pos:])
        return "".join(out)

    def subfloats(self, body, parent_label):
        parent_num = self.labels.get((parent_label or "").strip(), {}).get("num", "")
        for env in ("subfigure", "subtable"):
            begin = "\\begin{" + env + "}"
            end = "\\end{" + env + "}"
            out, pos, idx = [], 0, 0
            while True:
                i = body.find(begin, pos)
                if i == -1:
                    break
                e = i + len(begin)
                _, e = read_opt(body, e)
                _, e = read_arg(body, e)
                j = body.find(end, e)
                if j == -1:
                    break
                inner = body[e:j]
                caption, cs, ce = extract_command_arg(inner, "caption")
                if caption is not None:
                    inner = inner[:cs] + inner[ce:]
                lab = re.search(r"\\label\{([^}]*)\}", inner)
                letter = chr(ord("a") + idx)
                if lab:
                    num = self.labels.get(lab.group(1).strip(), {}).get("num", "")
                    if num and parent_num and num.startswith(parent_num) and len(num) > len(parent_num):
                        letter = num[len(parent_num):].strip("()")
                    elif num and not parent_num:
                        letter = num
                    inner = inner.replace(lab.group(0), "")
                idx += 1
                cap = (caption or "").strip()
                head = "\n\n\\emph{Panel (" + letter + ")" + (": " + cap if cap else "") + "}\n\n"
                out.append(body[pos:i])
                out.append(head + inner + "\n\n")
                pos = j + len(end)
            out.append(body[pos:])
            body = "".join(out)
        return body

    def floats_to_text(self, text):
        pattern = re.compile(r"\\begin\{(figure|table|sidewaystable|sidewaysfigure)(\*?)\}")
        out, pos = [], 0
        for m in pattern.finditer(text):
            if m.start() < pos:
                continue
            env = m.group(1) + m.group(2)
            end = "\\end{" + env + "}"
            e = m.end()
            _, e = read_opt(text, e)
            j = text.find(end, e)
            if j == -1:
                continue
            body = text[e:j]
            kind = "Figure" if "figure" in env else "Table"
            # the float's own caption is the first \caption outside a subfigure/subtable
            masked = re.sub(r"\\begin\{sub(figure|table)\}.*?\\end\{sub(figure|table)\}",
                            lambda mm: "\0" * len(mm.group(0)), body, flags=re.S)
            caption, cs, ce = extract_command_arg(masked, "caption")
            label = None
            if caption is not None:
                caption = body[cs:ce]
                caption_arg, _, _ = extract_command_arg(caption, "caption")
                lab = re.search(r"\\label\{([^}]*)\}", caption_arg)
                rest_masked = masked[:cs] + "\0" * (ce - cs) + masked[ce:]
                lab2 = re.search(r"\\label\{([^}]*)\}", rest_masked)
                if lab:
                    label = lab.group(1)
                elif lab2:
                    label = lab2.group(1)
                    body = body[:lab2.start()] + " " * (lab2.end() - lab2.start()) + body[lab2.end():]
                body = body[:cs] + body[ce:]
                caption = caption_arg
            body = self.subfloats(body, label)
            body = self.images_to_text(body)
            out.append(text[pos:m.start()])
            out.append(self.header(kind, label, caption or "") + body + "\n\n")
            pos = j + len(end)
        out.append(text[pos:])
        return "".join(out)

    # -- headings
    def headings(self, text):
        counters = [0, 0, 0]
        appendix = [False]
        levels = {"section": 0, "subsection": 1, "subsubsection": 2}

        def fmt():
            first = chr(ord("A") + counters[0] - 1) if appendix[0] and counters[0] > 0 else str(counters[0])
            return first

        def current(level):
            parts = [fmt()] + [str(c) for c in counters[1:level + 1]]
            return ".".join(parts)

        def sync(num, level):
            parts = num.split(".")
            if len(parts) != level + 1:
                return False
            try:
                p0 = parts[0]
                if p0.isdigit():
                    counters[0] = int(p0)
                elif len(p0) == 1 and p0.isalpha():
                    counters[0] = ord(p0.upper()) - ord("A") + 1
                    appendix[0] = True
                else:
                    return False
                for k in range(1, level + 1):
                    counters[k] = int(parts[k])
                for k in range(level + 1, 3):
                    counters[k] = 0
                return True
            except ValueError:
                return False

        pattern = re.compile(r"\\(appendix)(?![a-zA-Z])|\\(section|subsection|subsubsection)(\*?)(?![a-zA-Z])")
        out, pos = [], 0
        for m in pattern.finditer(text):
            if m.start() < pos:
                continue
            if m.group(1):
                appendix[0] = True
                counters[:] = [0, 0, 0]
                out.append(text[pos:m.start()])
                pos = m.end()
                continue
            level = levels[m.group(2)]
            e = m.end()
            _, e = read_opt(text, e)
            title, e2 = read_arg(text, e)
            if title is None:
                continue
            lab = re.match(r"\s*\\label\{([^}]*)\}", text[e2:])
            lab_in_title = re.search(r"\\label\{([^}]*)\}", title)
            label = (lab.group(1) if lab else (lab_in_title.group(1) if lab_in_title else None))
            title = re.sub(r"\\label\{[^}]*\}", "", title).strip()
            out.append(text[pos:m.start()])
            if m.group(3) == "*":
                out.append("\\" + m.group(2) + "*{" + title + "}")
            else:
                number = None
                if label and label.strip() in self.labels and self.labels[label.strip()]["num"]:
                    number = self.labels[label.strip()]["num"]
                    if not sync(number, level):
                        number = number
                if number is None:
                    counters[level] += 1
                    for k in range(level + 1, 3):
                        counters[k] = 0
                    number = current(level)
                prefix = "Appendix " if (appendix[0] and level == 0) else ""
                out.append("\\" + m.group(2) + "*{" + prefix + number + ". " + title + "}")
            pos = e2 + (lab.end() if lab else 0)
        out.append(text[pos:])
        return "".join(out)

    # -- equations
    def equations(self, text):
        for env in MATH_ENVS:
            pattern = re.compile(r"(\\begin\{" + env + r"\})(.*?)(\\end\{" + env + r"\})", re.S)

            def repl(m):
                def lab(mm):
                    number = self.labels.get(mm.group(1).strip(), {}).get("num")
                    return (" \\qquad \\text{(" + number + ")} ") if number else ""
                return m.group(1) + re.sub(r"\\label\{([^}]*)\}", lab, m.group(2)) + m.group(3)
            text = pattern.sub(repl, text)
        return text

    # -- references
    def references(self, text):
        def one(label, with_kind=False, capital=True):
            label = label.strip()
            number = self.num(label)
            if number is None:
                return "[unresolved reference: " + tex_escape_path(label) + "]"
            if with_kind:
                kind = KIND_NAMES.get(self.labels[label]["kind"], "")
                if kind:
                    return (kind if capital else kind.lower()) + "~" + number
            return number

        text = re.sub(r"\\eqref\{([^}]*)\}", lambda m: "(" + one(m.group(1)) + ")", text)
        text = re.sub(r"\\pageref\*?\{([^}]*)\}",
                      lambda m: self.labels.get(m.group(1).strip(), {}).get("page") or "[unresolved page reference]", text)
        text = re.sub(r"\\(autoref|Cref|Autoref)\*?\{([^}]*)\}",
                      lambda m: ", ".join(one(x, True, True) for x in m.group(2).split(",")), text)
        text = re.sub(r"\\cref\*?\{([^}]*)\}",
                      lambda m: ", ".join(one(x, True, False) for x in m.group(1).split(",")), text)
        text = re.sub(r"\\(ref|vref|subref)\*?\{([^}]*)\}", lambda m: one(m.group(2)), text)
        text = re.sub(r"\\nameref\*?\{([^}]*)\}", lambda m: one(m.group(1)), text)
        return text


# ----------------------------------------------------------------------------- pandoc

def find_pandoc(explicit):
    if explicit:
        p = Path(explicit)
        return str(p) if p.is_file() else None
    hit = shutil.which("pandoc")
    if hit:
        return hit
    for c in PANDOC_CANDIDATES:
        if Path(c).is_file():
            return c
    return None


def run_pandoc(pandoc, args, cwd, stdin=None):
    proc = subprocess.run([pandoc] + args, cwd=str(cwd), input=stdin, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=900)
    return proc.returncode, proc.stdout, proc.stderr


def tex_fragment_to_text(pandoc, fragment, cwd, macros=""):
    doc = "\\documentclass{article}\n" + macros + "\n\\begin{document}\n" + fragment + "\n\\end{document}\n"
    code, out, _ = run_pandoc(pandoc, ["-f", "latex", "-t", "plain", "--wrap=none"], cwd, stdin=doc)
    out = re.sub(r"\s+", " ", out).strip()
    return out if code == 0 and out else re.sub(r"\s+", " ", re.sub(r"\\[a-zA-Z]+|[{}]", "", fragment)).strip()


# ----------------------------------------------------------------------------- post-processing

def mask_math_and_code(md):
    md = re.sub(r"```.*?```", "", md, flags=re.S)
    md = re.sub(r"\$\$.*?\$\$", "", md, flags=re.S)
    md = re.sub(r"\$`.*?`\$", "", md, flags=re.S)
    md = re.sub(r"(?<!\\)\$[^$\n]*?(?<!\\)\$", "", md)
    md = re.sub(r"`[^`\n]*`", "", md)
    return md


def clean_references(refs):
    """Remove the HTML wrappers that citeproc adds and the protective braces from the .bib file."""
    refs = re.sub(r"^</?div[^>]*>[ \t]*\n?", "", refs, flags=re.M)
    lines = []
    for line in refs.split("\n"):
        if "$" not in line:
            line = line.replace("{", "").replace("}", "")
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def move_references(md, marker):
    """Move the bibliography that citeproc appends at the end to where \\printbibliography was,
    leaving the footnote definitions at the end of the file."""
    heads = [m for m in re.finditer(r"^#+ References\s*$", md, flags=re.M)]
    if not heads:
        return md.replace(marker, "")
    h = heads[-1]
    tail = md[h.start():]
    fn = re.search(r"^\[\^[^\]]+\]:", tail, flags=re.M)
    refs = clean_references(tail[:fn.start()] if fn else tail).rstrip() + "\n"
    footnotes = tail[fn.start():] if fn else ""
    rest = md[:h.start()].rstrip() + "\n"
    if marker in rest:
        rest = rest.replace(marker, "\n" + refs + "\n", 1).replace(marker, "")
        return rest.rstrip() + "\n\n" + footnotes
    return rest + "\n" + refs + "\n" + footnotes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out-dir")
    ap.add_argument("--status", help="publication status line printed under the authors, e.g. "
                                     "'Forthcoming, Journal of Financial Economics.'")
    ap.add_argument("--pdf-url", help="URL of the PDF, added to the note at the top")
    ap.add_argument("--version-note", help="one sentence added to the note at the top saying how this text "
                                           "relates to the published article, e.g. 'The text is the authors' "
                                           "final version and differs from the published article only in the "
                                           "journal's copyediting changes.'")
    ap.add_argument("--pandoc", help="path to the pandoc executable")
    ap.add_argument("--no-aux", action="store_true", help="convert even though there is no .aux file "
                                                          "(references are then left unresolved)")
    ap.add_argument("--no-citeproc", action="store_true", help="do not render citations from the .bib file")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_file():
        sys.exit(f"ERROR: {root} not found")
    root_dir = root.parent
    out_dir = Path(args.out_dir).resolve() if args.out_dir else default_out_dir(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    pandoc = find_pandoc(args.pandoc)
    if pandoc is None:
        sys.exit("ERROR: pandoc not found. Install it (https://pandoc.org/installing.html) or pass --pandoc PATH.")

    # 1. flatten
    summary = {}
    flat = flatten(root, summary)
    flat_path = out_dir / f"{root.stem}_flat.tex"
    flat_path.write_text(flat, encoding="utf-8")

    m_begin = re.search(r"\\begin\{document\}", flat)
    m_end = re.search(r"\\end\{document\}", flat)
    if not m_begin:
        sys.exit("ERROR: no \\begin{document} in the flattened file; pass the paper's root .tex file.")
    preamble = flat[:m_begin.start()]
    body = flat[m_begin.end():m_end.start() if m_end else len(flat)]

    # 2. labels
    labels = {}
    aux = root.with_suffix(".aux")
    aux_note = ""
    if aux.is_file():
        parse_aux(aux, labels)
        for m in re.finditer(r"\\externaldocument(?:\[[^\]]*\])?\{([^}]+)\}", preamble):
            parse_aux(root_dir / (m.group(1).strip() + ".aux"), labels)
        newest_src = max((root_dir / f).stat().st_mtime for f in summary["order"] if (root_dir / f).is_file())
        if aux.stat().st_mtime < newest_src:
            aux_note = ("WARNING: the .aux file is older than at least one source file; recompile the paper "
                        "so that the numbers of sections, tables, figures, and equations are current.")
    elif not args.no_aux:
        sys.exit(f"ERROR: {aux.name} not found next to the root file. Compile the paper first (full "
                 "pdflatex/biber sequence) so that reference numbers can be read, or pass --no-aux.")

    conv = Converter(labels, use_aux=bool(labels))

    # 3. title block
    title, _, _ = extract_command_arg(preamble, "title")
    author_arg, _, _ = extract_command_arg(preamble, "author")
    if title is None:
        title, ts, te = extract_command_arg(body, "title")
        if title is not None:
            body = body[:ts] + body[te:]
    if author_arg is None:
        author_arg, a_s, a_e = extract_command_arg(body, "author")
        if author_arg is not None:
            body = body[:a_s] + body[a_e:]
    title_thanks = ""
    if title:
        mt = re.search(r"\\thanks(?![a-zA-Z])", title)
        if mt:
            arg, e = read_arg(title, mt.end())
            if arg is not None:
                title_thanks = arg.strip()
                title = title[:mt.start()] + title[e:]
    authors, thanks = split_authors(author_arg or "")
    thanks = "\n\n".join(x for x in (title_thanks, thanks) if x)
    macros = collect_macros(preamble)

    # 4. body transforms
    marker = "REFERENCESPLACEHOLDERQZX"
    n_printbib = len(re.findall(r"\\printbibliography(?![a-zA-Z])", body))
    body = re.sub(r"\\printbibliography(?![a-zA-Z])(\[[^\]]*\])?", "\n\n" + marker + "\n\n", body, count=1)
    if n_printbib == 0:
        mb = re.search(r"\\bibliography\{[^}]*\}", body)
        if mb:
            body = body[:mb.start()] + "\n\n" + marker + "\n\n" + body[mb.end():]

    abstract_block = ""
    ma = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", body, flags=re.S)
    if ma:
        abstract_block = "\\section*{Abstract}\n\n" + ma.group(1).strip() + "\n\n"
        body = body[:ma.start()] + "ABSTRACTPLACEHOLDERQZX" + body[ma.end():]
    thanks_block = ("\\section*{Author information and acknowledgments}\n\n" + thanks + "\n\n") if thanks else ""
    if "ABSTRACTPLACEHOLDERQZX" in body:
        body = body.replace("ABSTRACTPLACEHOLDERQZX", abstract_block + thanks_block)
    else:
        body = thanks_block + body

    body = unwrap_envs(body)
    body = conv.tables(body)
    body = conv.floats_to_text(body)
    body = conv.images_to_text(body)          # images outside floats
    body = conv.headings(body)
    body = conv.equations(body)
    body = conv.references(body)
    body = re.sub(r"\\label\{[^}]*\}", "", body)
    body = drop_commands(body)
    body = re.sub(r"\n{3,}", "\n\n", body)

    doc = ("\\documentclass{article}\n" + macros + "\n\\begin{document}\n" + body + "\n\\end{document}\n")
    pandoc_tex = out_dir / f"{root.stem}_pandoc.tex"
    pandoc_tex.write_text(doc, encoding="utf-8")

    # 5. pandoc
    bibs, bib_missing = bib_files(preamble, flat, root_dir)
    pargs = [str(pandoc_tex), "-f", "latex", "-t", "gfm-tex_math_gfm+tex_math_dollars", "--wrap=none", "--shift-heading-level-by=1"]
    if bibs and not args.no_citeproc:
        pargs += ["--citeproc", "-M", "reference-section-title=References", "-M", "link-citations=false"]
        for b in bibs:
            pargs += ["--bibliography", str(b)]
    code, md, err = run_pandoc(pandoc, pargs, root_dir)
    if code != 0:
        print(err[-4000:])
        sys.exit(f"ERROR: pandoc failed (exit code {code}). The pre-processed LaTeX is at {pandoc_tex}")

    # 6. post-process
    md = move_references(md, marker)
    md = md.replace("\\[Image omitted:", "[Image omitted:").replace("\\[unresolved reference:", "[unresolved reference:")
    md = re.sub(r"(\[(?:Image omitted|unresolved reference):[^\]\n]*?)\\\]", r"\1]", md)
    md = re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"

    title_txt = tex_fragment_to_text(pandoc, title, root_dir, macros) if title else root.stem
    author_txt = [tex_fragment_to_text(pandoc, a, root_dir, macros) for a in authors]
    head = ["# " + title_txt, ""]
    if author_txt:
        head += ["**Authors:** " + ", ".join(author_txt), ""]
    if args.status:
        head += ["**Publication status:** " + args.status.strip(), ""]
    note = (f"*This is a plain-text (Markdown) version of the paper, generated on {datetime.now():%Y-%m-%d} "
            "from the paper's LaTeX source so that text-based tools can read the full paper. Figure images "
            "are omitted (their captions and notes are kept), and table layout is simplified.")
    if args.version_note:
        note += " " + args.version_note.strip()
    if args.pdf_url:
        note += f" The PDF is at <{args.pdf_url.strip()}>."
    note += "*"
    head += [note, ""]
    md = "\n".join(head) + "\n" + md
    md_path = out_dir / f"{root.stem}.md"
    md_path.write_text(md, encoding="utf-8")

    # 7. summary
    masked = mask_math_and_code(md)
    leftovers = Counter(re.findall(r"\\[a-zA-Z]{2,}", masked))
    warnings = [l for l in err.splitlines() if "[WARNING]" in l]
    cite_missing = sorted(set(re.findall(r"citation (\S+) not found", err)))
    print(f"Markdown file:      {md_path}")
    print(f"Flattened LaTeX:    {flat_path}")
    print(f"Pandoc input:       {pandoc_tex}")
    print(f"Pandoc:             {pandoc}")
    print(f"Lines: {md.count(chr(10))}; words: {len(md.split())}; characters: {len(md)}")
    print(f"Source files: root plus {len(summary['order']) - 1} input files")
    print(f"Labels read from .aux: {len(labels)}")
    print(f"Floats rewritten: {conv.floats['Table']} tables, {conv.floats['Figure']} figures; images omitted: {conv.images}")
    n_html_tables = len(re.findall(r"<table", md))
    n_pipe_tables = len(re.findall(r"^\|[:|-]+\|\s*$", md, flags=re.M))
    n_tabular_in = doc.count("\\begin{tabular}")
    print(f"Tables: {n_tabular_in} tabular environments given to pandoc; in the output, "
          f"{n_html_tables} HTML tables and {n_pipe_tables} pipe tables")
    print(f"Bibliography files: {', '.join(b.name for b in bibs) if bibs else 'none found'}")
    if aux_note:
        print(aux_note)
    problems = False
    if summary["missing"]:
        problems = True
        print(f"MISSING INPUTS ({len(summary['missing'])}):")
        for src, target in summary["missing"]:
            print(f"  {target}  (included from {src})")
    if bib_missing:
        problems = True
        print("BIB FILES NOT FOUND: " + ", ".join(bib_missing))
    if conv.unresolved:
        problems = True
        print(f"UNRESOLVED REFERENCES ({len(conv.unresolved)} labels): " +
              ", ".join(f"{k} (x{v})" for k, v in conv.unresolved.most_common(40)))
    if conv.unnumbered_floats:
        problems = True
        print(f"FLOATS WITHOUT A NUMBER ({len(conv.unnumbered_floats)}):")
        for kind, label, cap in conv.unnumbered_floats:
            print(f"  {kind} [{label}] {cap}")
    if cite_missing:
        problems = True
        print(f"CITATION KEYS NOT FOUND IN THE BIB FILE ({len(cite_missing)}): " + ", ".join(cite_missing[:60]))
    other = [w for w in warnings if "not found" not in w]
    if other:
        problems = True
        print(f"OTHER PANDOC WARNINGS ({len(other)}); first 25:")
        for w in other[:25]:
            print("  " + w[:300])
    if leftovers:
        problems = True
        print(f"LATEX COMMANDS LEFT IN THE OUTPUT ({sum(leftovers.values())} occurrences, outside math): " +
              ", ".join(f"{k} (x{v})" for k, v in leftovers.most_common(30)))
    n_marker = md.count("[unresolved reference:")
    if n_marker:
        print(f"'[unresolved reference: ...]' markers in the output: {n_marker}")
    if not problems:
        print("No problems detected.")


if __name__ == "__main__":
    main()
