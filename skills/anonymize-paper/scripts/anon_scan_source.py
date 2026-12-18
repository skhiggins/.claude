"""Scan the LaTeX source of a paper for information that identifies the authors.

Usage:
  python anon_scan_source.py ROOT.tex [--term TEXT ...] [--write-terms terms.json]

The script follows \\input/\\include/\\subfile from ROOT.tex in document order, ignoring
comments, comment environments, \\iffalse blocks, and everything after \\end{document}.
It prints these sections:

  SETUP      which parts of the single-source anonymization setup already exist
  TERMS      search terms derived from the title block (author names, affiliations,
             emails, identifiers such as IRB or registry numbers in the title footnote)
  SWITCHES   every use of \\nonanon{...}, \\anononly{...}, and \\ifdefined\\anonversion
  HITS       matches of the terms and of generic patterns outside the title block,
             marked [in-nonanon] when the match is already inside \\nonanon{...}
  OWNBIB     bibliography entries with one of the authors as author or editor, and
             where each is cited
  LINKS      \\url and \\href targets (flagged ones first, then a count per domain)
  RASTER     raster figures (png/jpg) that are included, to be viewed for names or logos
  WARNING    includes that could not be found

--write-terms saves the derived terms as JSON for anon_check_pdf.py. Save that file in a
scratch folder, never in the project: it contains the authors' names.
"""

import argparse
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from anon_common import (command_groups, compiled_generic, match_brace,  # noqa: E402
                         strip_comments_keep_offsets, term_regex)

INPUT_RE = re.compile(r"\\(?:input|include|subfile)\s*\{([^}]+)\}")
GRAPHIC_RE = re.compile(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}")
GRAPHICSPATH_RE = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^}]*\})+)\s*\}")
CITE_RE = re.compile(r"\\(?:[A-Za-z]*cite[A-Za-z]*|nocite)\*?\s*(?=[\[{])")
URL_RE = re.compile(r"\\(url|href)\s*\{")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IDENT_RE = re.compile(r"\b[A-Z]{2,}[A-Z0-9]*[- ]?\d[\w-]{2,}\b")
RASTER_EXTS = [".png", ".jpg", ".jpeg"]
ALL_EXTS = [".pdf", ".png", ".jpg", ".jpeg", ".eps"]

AFFIL_STOP = {
    "university", "universidad", "universite", "universität", "school", "college", "institute",
    "department", "dept", "faculty", "center", "centre", "of", "the", "and", "for", "at", "in",
    "management", "business", "economics", "finance", "research", "national", "bureau", "bank",
    "federal", "reserve", "graduate", "studies", "policy", "public", "law", "state", "city",
    "new", "de", "la", "del", "du", "e", "y",
}
ACCENTS = {
    "'": dict(zip("aeiouyAEIOUYn", "áéíóúýÁÉÍÓÚÝń")),
    "`": dict(zip("aeiouAEIOU", "àèìòùÀÈÌÒÙ")),
    '"': dict(zip("aeiouAEIOU", "äëïöüÄËÏÖÜ")),
    "^": dict(zip("aeiouAEIOU", "âêîôûÂÊÎÔÛ")),
    "~": dict(zip("anoANO", "ãñõÃÑÕ")),
}


def tex_to_text(s):
    """Rough conversion of a TeX fragment to plain text (accents, braces, simple commands)."""
    def acc(m):
        return ACCENTS.get(m.group(1), {}).get(m.group(2), m.group(2))
    s = re.sub(r"\\(['`\"^~])\s*\{?\\?([A-Za-z])\}?", acc, s)
    s = re.sub(r"\\c\s*\{c\}", "ç", s)
    s = s.replace("~", " ").replace("\\&", "&").replace("\\ ", " ")
    s = re.sub(r"\\[A-Za-z]+\*?", " ", s)
    s = re.sub(r"[{}\[\]]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def blank(text, start, end):
    return text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]


def clean_source(text, is_root):
    """Blank out everything that TeX does not typeset: comments, comment environments,
    \\iffalse...\\fi blocks, and the rest of the file after \\end{document} or \\endinput."""
    text = strip_comments_keep_offsets(text)
    for pat in (r"\\begin\{comment\}.*?\\end\{comment\}", r"\\iffalse\b.*?\\fi\b"):
        for m in list(re.finditer(pat, text, re.DOTALL)):
            text = blank(text, m.start(), m.end())
    for pat in (r"\\endinput\b", r"\\end\{document\}") if is_root else (r"\\endinput\b",):
        m = re.search(pat, text)
        if m:
            text = blank(text, m.end(), len(text))
    return text


class Scan:
    def __init__(self, root):
        self.root = root
        self.base = root.parent
        self.files = OrderedDict()   # path -> cleaned text, in order of first inclusion
        self.raw = {}
        self.warnings = []
        self.active = []
        self.graphicspaths = []
        self.rasters = OrderedDict()
        self.missing_figs = []

    def rel(self, path):
        try:
            return path.relative_to(self.base).as_posix()
        except ValueError:
            return path.as_posix()

    def resolve_figure(self, target, texdir):
        dirs = [self.base, texdir] + [self.base / g for g in self.graphicspaths]
        has_ext = Path(target).suffix.lower() in set(ALL_EXTS) | {".ps"}
        for d in dirs:
            cand = d / target
            if has_ext:
                if cand.exists():
                    return cand
            else:
                for ext in ALL_EXTS:
                    c2 = cand.with_name(cand.name + ext)
                    if c2.exists():
                        return c2
        return None

    def process(self, path):
        path = path.resolve()
        if path in self.active:
            self.warnings.append(f"circular include of {self.rel(path)}, skipped")
            return
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            self.warnings.append(f"could not read {self.rel(path)}: {e}")
            return
        self.active.append(path)
        text = clean_source(raw, path == self.root)
        if path not in self.files:
            self.files[path] = text
            self.raw[path] = raw
        for lineno, line in enumerate(text.split("\n"), 1):
            for m in GRAPHICSPATH_RE.finditer(line):
                for entry in re.finditer(r"\{([^}]*)\}", m.group(1)):
                    if entry.group(1) not in self.graphicspaths:
                        self.graphicspaths.append(entry.group(1))
            events = [(m.start(), "fig", m.group(1)) for m in GRAPHIC_RE.finditer(line)]
            events += [(m.start(), "input", m.group(1)) for m in INPUT_RE.finditer(line)]
            for _, kind, arg in sorted(events):
                arg = arg.strip()
                if kind == "fig":
                    res = self.resolve_figure(arg, path.parent)
                    if res is None:
                        self.missing_figs.append(f"{self.rel(path)}:{lineno} {arg}")
                    elif res.suffix.lower() in RASTER_EXTS and res not in self.rasters:
                        self.rasters[res] = f"{self.rel(path)}:{lineno}"
                else:
                    target = arg if arg.lower().endswith(".tex") else arg + ".tex"
                    cand = self.base / target
                    if not cand.exists() and (path.parent / target).exists():
                        cand = path.parent / target
                    if not cand.exists() and (self.base / arg).is_file():
                        cand = self.base / arg
                    if cand.exists():
                        self.process(cand)
                    else:
                        self.warnings.append(f"{self.rel(path)}:{lineno} includes {target}, which was not found")
        self.active.pop()


def line_of(text, offset):
    return text.count("\n", 0, offset) + 1


def context(text, start, end, width=70):
    a = max(0, start - width)
    b = min(len(text), end + width)
    return re.sub(r"\s+", " ", text[a:b]).strip()


def titleblock_spans(raw, text):
    """Character spans of the title block in the root file."""
    m1 = re.search(r"^%<\*titleblock>", raw, re.M)
    m2 = re.search(r"^%</titleblock>", raw, re.M)
    if m1 and m2 and m2.start() > m1.start():
        return [(m1.start(), m2.end())], True
    spans = []
    for cmd in ("title", "author", "date", "affil", "address", "institute", "email", "thanks"):
        for s, e, _ in command_groups(text, cmd):
            spans.append((s, e))
    return spans, False


def derive_terms(root_text):
    names, affils, emails, idents = [], [], [], []

    def add(lst, item):
        item = item.strip(" .,;:")
        if item and item.lower() not in (x.lower() for x in lst):
            lst.append(item)

    aff_sources = []
    for _, _, content in command_groups(root_text, "author"):
        body = content
        # pull out \thanks{...}, \footnote{...}, \affil-like groups inside \author
        for cmd in ("thanks", "footnote", "inst", "textsuperscript", "footnotemark"):
            for s, e, inner in sorted(command_groups(body, cmd), reverse=True):
                if cmd in ("thanks", "footnote"):
                    aff_sources.append(inner)
                body = body[:s] + " " + body[e:]
        for piece in re.split(r"\\and\b|\\AND\b|\\\\|,|;|\band\b|&", body):
            name = tex_to_text(piece)
            toks = [t for t in name.split() if re.search(r"[^\W\d_]", t)]
            if not toks or len(" ".join(toks)) < 3:
                continue
            if any(t.lower() in AFFIL_STOP for t in toks) and len(toks) > 1:
                aff_sources.append(piece)   # an affiliation line inside \author
                continue
            add(names, " ".join(toks))
            surname = toks[-1] if toks[-1].rstrip(".").lower() not in ("jr", "sr", "ii", "iii") else toks[-2 if len(toks) > 1 else -1]
            if len(surname) >= 3:
                add(names, surname)
    for cmd in ("affil", "address", "institute", "email", "affiliation"):
        for _, _, content in command_groups(root_text, cmd):
            aff_sources.append(content)

    for src in aff_sources:
        for em in EMAIL_RE.findall(src):
            add(emails, em)
            add(emails, em.split("@", 1)[1])
        cleaned = src
        for cmd in ("url", "href", "texttt", "email"):
            for s, e, inner in sorted(command_groups(cleaned, cmd), reverse=True):
                cleaned = cleaned[:s] + " " + cleaned[e:]
        cleaned = EMAIL_RE.sub(" ", cleaned)
        for chunk in re.split(r",|;|\band\b|\\\\|\.\s", tex_to_text(cleaned)):
            chunk = chunk.strip(" .")
            if len(chunk) < 3 or not re.search(r"[A-Z]", chunk):
                continue
            add(affils, chunk)
            toks = [t for t in re.findall(r"[^\W\d_]{3,}", chunk) if t.lower() not in AFFIL_STOP and t[0].isupper()]
            if len(chunk.split()) > 1:
                for t in toks:
                    add(affils, t)

    # identifiers (IRB, registry, grant numbers) and links in the footnotes of the title block
    notes = []
    for cmd in ("title", "author"):
        for _, _, content in command_groups(root_text, cmd):
            for sub in ("thanks", "footnote"):
                notes += [inner for _, _, inner in command_groups(content, sub)]
    for note in notes:
        for m in re.finditer(r"\\(?:url|href)\s*\{([^}]*)\}", note):
            u = re.sub(r"^https?://(www\.)?", "", m.group(1)).rstrip("/")
            if not EMAIL_RE.fullmatch(u):
                add(idents, u)
        for m in IDENT_RE.finditer(tex_to_text(re.sub(r"\\(?:url|href)\s*\{[^}]*\}", " ", note))):
            add(idents, m.group(0))
    return OrderedDict(names=names, affiliations=affils, emails=emails, identifiers=idents)


def parse_bib(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    heads = list(re.finditer(r"^@(\w+)\s*\{\s*([^,\s]+)\s*,", text, re.M))
    out = []
    for i, m in enumerate(heads):
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        body = text[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        fields = {}
        for name in ("author", "editor", "title", "year", "date"):
            fm = re.search(r"^\s*" + name + r"\s*=\s*", body, re.M | re.I)
            if not fm:
                continue
            j = fm.end()
            if j < len(body) and body[j] == "{":
                k = match_brace(body, j)
                val = body[j + 1:k] if k != -1 else ""
            elif j < len(body) and body[j] == '"':
                k = body.find('"', j + 1)
                val = body[j + 1:k] if k != -1 else ""
            else:
                val = re.match(r"[^,\n]*", body[j:]).group(0)
            fields[name] = re.sub(r"\s+", " ", val)
        out.append((m.group(2), fields))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--term", action="append", default=[], help="extra text to search for (repeatable)")
    ap.add_argument("--write-terms", help="save the terms as JSON here (use a scratch folder)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    root = Path(args.root).resolve()
    if not root.exists():
        sys.exit(f"ERROR: {root} not found")
    sc = Scan(root)
    sc.process(root)
    root_text, root_raw = sc.files[root], sc.raw[root]
    if "\\documentclass" not in root_text:
        print("WARNING\tthe root file has no \\documentclass; pass the file that is compiled")

    # ---------------- SETUP ----------------
    wrapper = root.with_name(root.stem + "_anon.tex")
    title_page = root.with_name("title_page.tex")
    tb_spans, has_tags = titleblock_spans(root_raw, root_text)
    state = [
        ("switches (\\nonanon, \\anononly) defined in root", bool(re.search(r"\\newcommand\s*\{?\\nonanon", root_text))),
        ("override block (\\ifdefined\\anonversion) in root", "\\ifdefined\\anonversion" in root_text),
        ("titleblock tags in root", has_tags),
        ("abstract tags in root", bool(re.search(r"^%<\*abstract>", root_raw, re.M) and re.search(r"^%</abstract>", root_raw, re.M))),
        (f"wrapper {wrapper.name}", wrapper.exists()),
        (f"title page {title_page.name}", title_page.exists()),
    ]
    for label, ok in state:
        print(f"SETUP\t{'yes' if ok else 'NO '}\t{label}")
    if re.search(r"biblatex", root_text):
        backend = "bibtex" if re.search(r"backend\s*=\s*bibtex", root_text) else "biber"
    elif re.search(r"\\bibliography\s*\{", "\n".join(sc.files.values())):
        backend = "bibtex"
    else:
        backend = "none"
    print(f"SETUP\tinfo\tbibliography backend: {backend}")
    print(f"SETUP\tinfo\ttex files read: {len(sc.files)}")
    m = re.search(r"pdfauthor\s*=|pdfusetitle|pdftitle\s*=", "\n".join(sc.files.values()))
    if m:
        print("SETUP\tinfo\thyperref sets PDF metadata (pdfauthor/pdftitle/pdfusetitle); check the PDF's document properties")

    # ---------------- TERMS ----------------
    terms = derive_terms(root_text)
    terms["extra"] = list(args.term)
    for key, vals in terms.items():
        print(f"TERMS\t{key}\t" + (" | ".join(vals) if vals else "(none found)"))
    if not terms["names"]:
        print("WARNING\tno author names found in \\author{...}; pass them with --term")
    if args.write_terms:
        Path(args.write_terms).parent.mkdir(parents=True, exist_ok=True)
        Path(args.write_terms).write_text(json.dumps(terms, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"TERMS\tsaved\t{args.write_terms}")

    # ---------------- SWITCHES ----------------
    for path, text in sc.files.items():
        for m in re.finditer(r"\\(nonanon|anononly)\s*\{|\\ifdefined\\anonversion|\\def\\anonversion", text):
            ln = line_of(text, m.start())
            line = text.split("\n")[ln - 1].strip()
            if re.search(r"\\(re)?newcommand\s*\{?\\(nonanon|anononly)", line):
                continue
            print(f"SWITCH\t{sc.rel(path)}:{ln}\t{context(text, m.start(), m.end(), 60)}")

    # ---------------- HITS ----------------
    term_pats = []
    for key in ("names", "affiliations", "emails", "identifiers", "extra"):
        for t in terms[key]:
            term_pats.append((key, t, term_regex(t)))
    generic = compiled_generic()
    n_hits = 0
    for path, text in sc.files.items():
        skip_spans = tb_spans if path == root else []
        nonanon_spans = [(s, e) for s, e, _ in command_groups(text, "nonanon")]
        found = []
        for key, t, rx in term_pats:
            for m in rx.finditer(text):
                found.append((m.start(), m.end(), key, t))
        for cat, rx in generic:
            for m in rx.finditer(text):
                found.append((m.start(), m.end(), cat, m.group(0)))
        seen = set()
        for s, e, cat, what in sorted(found):
            if any(a <= s < b for a, b in skip_spans):
                continue
            ln = line_of(text, s)
            if (ln, cat, what.lower()) in seen:
                continue
            seen.add((ln, cat, what.lower()))
            mark = " [in-nonanon]" if any(a <= s < b for a, b in nonanon_spans) else ""
            print(f"HIT\t{cat}{mark}\t{sc.rel(path)}:{ln}\t{what}\t{context(text, s, e)}")
            n_hits += 1
    print(f"HITS\ttotal\t{n_hits}")

    # ---------------- OWNBIB ----------------
    alltext = "\n".join(sc.files.values())
    bibfiles = []
    for m in re.finditer(r"\\addbibresource\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", alltext):
        bibfiles.append(m.group(1).strip())
    for m in re.finditer(r"\\bibliography\s*\{([^}]+)\}", alltext):
        bibfiles += [b.strip() + ("" if b.strip().endswith(".bib") else ".bib") for b in m.group(1).split(",")]
    cited = {}
    nocite_all = False
    for path, text in sc.files.items():
        for m in CITE_RE.finditer(text):
            i = m.end()
            while i < len(text) and text[i] in "[{":
                if text[i] == "[":
                    j = text.find("]", i)
                    if j == -1:
                        break
                    i = j + 1
                else:
                    j = match_brace(text, i)
                    if j == -1:
                        break
                    for key in text[i + 1:j].split(","):
                        key = key.strip()
                        if key == "*":
                            nocite_all = True
                        elif key:
                            cited.setdefault(key, []).append(f"{sc.rel(path)}:{line_of(text, i)}")
                    i = j + 1
    surnames = [n for n in terms["names"] if " " not in n]
    sur_rx = [(s, term_regex(s)) for s in surnames]
    n_own = 0
    for bf in bibfiles:
        bpath = sc.base / bf
        if not bpath.exists():
            print(f"WARNING\tbibliography file {bf} not found")
            continue
        for key, fields in parse_bib(bpath):
            people = tex_to_text(fields.get("author", "") + " ; " + fields.get("editor", ""))
            who = [s for s, rx in sur_rx if rx.search(people)]
            if not who:
                continue
            n_own += 1
            where = cited.get(key)
            status = ("CITED at " + ", ".join(where[:6]) + (" ..." if where and len(where) > 6 else "")) if where else (
                "in the reference list through \\nocite{*}" if nocite_all else "not cited")
            year = fields.get("year") or fields.get("date", "")[:4]
            print(f"OWNBIB\t{key}\t{'/'.join(who)}\t{year}\t{tex_to_text(fields.get('title', ''))[:90]}\t{status}")
    print(f"OWNBIB\ttotal\t{n_own} entries in {len(bibfiles)} bibliography file(s) list an author of this paper")

    # ---------------- LINKS ----------------
    domains = {}
    for path, text in sc.files.items():
        skip_spans = tb_spans if path == root else []
        nonanon_spans = [(s, e) for s, e, _ in command_groups(text, "nonanon")]
        for m in URL_RE.finditer(text):
            close = match_brace(text, m.end() - 1)
            if close == -1 or any(a <= m.start() < b for a, b in skip_spans):
                continue
            url = text[m.end():close].strip()
            flags = [cat for cat, rx in generic if rx.search(url)] + [k for k, t, rx in term_pats if rx.search(url)]
            dom = re.sub(r"^https?://(www\.)?", "", url).split("/")[0].lower()
            domains[dom] = domains.get(dom, 0) + 1
            if flags:
                mark = " [in-nonanon]" if any(a <= m.start() < b for a, b in nonanon_spans) else ""
                print(f"LINK\tflagged:{','.join(sorted(set(flags)))}{mark}\t{sc.rel(path)}:{line_of(text, m.start())}\t{url}")
    if domains:
        print("LINKS\tdomains\t" + ", ".join(f"{d} ({n})" for d, n in sorted(domains.items(), key=lambda x: (-x[1], x[0]))))

    # ---------------- RASTER ----------------
    for fig, where in sc.rasters.items():
        print(f"RASTER\t{where}\t{sc.rel(fig)}")
    print(f"RASTER\ttotal\t{len(sc.rasters)}")
    for mf in sc.missing_figs:
        print(f"WARNING\tfigure not found: {mf}")
    for w in sc.warnings:
        print(f"WARNING\t{w}")


if __name__ == "__main__":
    main()
