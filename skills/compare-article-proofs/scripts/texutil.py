"""Shared LaTeX text helpers for the compare-article-proofs scripts."""

import re
import unicodedata
from pathlib import Path

# ---------------------------------------------------------------------------
# Comments, flattening
# ---------------------------------------------------------------------------

_PCT = re.compile(r"(?<!\\)((?:\\\\)*)%")


def strip_comments(text: str) -> str:
    """Remove % comments the way TeX reads them.

    A comment-only line disappears entirely (it does not make a paragraph break).
    A line with content that ends in a comment is joined to the next line with no
    space, and the next line's leading whitespace is dropped.
    """
    out = []
    join_next = False
    for line in text.splitlines():
        m = _PCT.search(line)
        if m is not None and (line[: m.start()] + m.group(1)).strip() == "":
            continue  # comment-only line: invisible, and it does not end a pending join
        if join_next:
            join_next = False
            if line.strip() == "":
                out.append("\n\n")  # a blank line after "text %comment" still ends the paragraph
                continue
            line = line.lstrip()
            m = _PCT.search(line)
        if m is None:
            out.append(line + "\n")
            continue
        out.append(line[: m.start()] + m.group(1))
        join_next = True
    return "".join(out)


def remove_envs(text: str, names) -> str:
    for name in names:
        n = re.escape(name)
        text = re.sub(r"\\begin\{%s\}.*?\\end\{%s\}" % (n, n), "", text, flags=re.S)
    return text


_INPUT = re.compile(r"\\(input|include|subfile)\s*\{([^{}#]+)\}|\\input\s+([^\s{}\\%]+)")
_INPUT_MACRO_DEF = re.compile(
    r"\\(?:re)?newcommand\*?\s*\{?\\([A-Za-z]+)\}?\s*\[1\]\s*\{[^{}]*\\input\s*\{([^{}]*#1[^{}]*)\}"
)


def _resolve(name: str, dirs) -> Path | None:
    name = name.strip()
    for d in dirs:
        for cand in (name, name + ".tex"):
            p = (d / cand)
            if p.is_file():
                return p
    return None


def flatten(main: Path, input_macros: dict | None = None, warnings: list | None = None,
            files: list | None = None) -> str:
    """Return the main file with comments stripped and every \\input expanded recursively."""
    root = main.parent
    input_macros = dict(input_macros or {})
    warnings = warnings if warnings is not None else []
    files = files if files is not None else []

    def load(path: Path, depth: int) -> str:
        files.append(str(path))
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = raw.replace("\r\n", "\n")
        text = strip_comments(raw)
        text = remove_envs(text, ["comment", "filecontents*", "filecontents"])
        for m in _INPUT_MACRO_DEF.finditer(text):
            input_macros.setdefault(m.group(1), m.group(2))
        if depth > 25:
            warnings.append(f"input depth limit reached in {path}")
            return text

        def repl(m):
            name = m.group(2) or m.group(3)
            p = _resolve(name, [root, path.parent])
            if p is None:
                warnings.append(f"input not found: {name} (from {path.name})")
                return m.group(0)
            return load(p, depth + 1)

        text = _INPUT.sub(repl, text)
        for macro, template in input_macros.items():
            pat = re.compile(r"\\%s\s*\{([^{}#]+)\}" % re.escape(macro))

            def repl2(m, template=template):
                name = template.replace("#1", m.group(1).strip())
                p = _resolve(name, [root, path.parent])
                if p is None:
                    warnings.append(f"input not found: {name} (via \\{macro}, from {path.name})")
                    return m.group(0)
                return load(p, depth + 1)

            text = pat.sub(repl2, text)
        return text

    text = load(main, 0)
    end = text.find("\\end{document}")
    if end != -1:
        text = text[: end + len("\\end{document}")] + "\n"
    return text


# ---------------------------------------------------------------------------
# Brace helpers
# ---------------------------------------------------------------------------

def match_brace(text: str, i: int, open_="{", close="}") -> int:
    """text[i] is an opening brace; return the index just past its matching close (-1 if none)."""
    depth = 0
    n = len(text)
    j = i
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def unwrap_macro(text: str, name: str, n_drop: int, keep: bool = True, inner=None) -> str:
    """Rewrite every \\name[opt]{a1}...{a_n_drop}{X}.

    Optional [..] arguments and the first n_drop braced arguments are dropped. If keep is
    True the next braced argument X is kept (passed through inner() if given); if keep is
    False nothing more is consumed.
    """
    pat = re.compile(r"\\%s(?![A-Za-z@])\*?" % re.escape(name))
    out = []
    pos = 0
    while True:
        m = pat.search(text, pos)
        if m is None:
            out.append(text[pos:])
            break
        out.append(text[pos:m.start()])
        i = m.end()
        ok = True
        dropped = 0
        while True:
            j = skip_ws(text, i)
            if j < len(text) and text[j] == "[":
                e = match_brace(text, j, "[", "]")
                if e == -1:
                    ok = False
                    break
                i = e
                continue
            if dropped < n_drop and j < len(text) and text[j] == "{":
                e = match_brace(text, j)
                if e == -1:
                    ok = False
                    break
                i = e
                dropped += 1
                continue
            break
        if not ok or dropped < n_drop:
            out.append(m.group(0))
            pos = m.end()
            continue
        if keep:
            j = skip_ws(text, i)
            if j < len(text) and text[j] == "{":
                e = match_brace(text, j)
                if e != -1:
                    x = text[j + 1:e - 1]
                    out.append(" " + (inner(x) if inner else x) + " ")
                    pos = e
                    continue
            out.append(" ")
            pos = i
        else:
            out.append(" ")
            pos = i
    return "".join(out)


# ---------------------------------------------------------------------------
# Characters
# ---------------------------------------------------------------------------

_COMBINING = {
    "'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303",
    "=": "\u0304", ".": "\u0307", "c": "\u0327", "v": "\u030c", "u": "\u0306",
    "H": "\u030b", "k": "\u0328", "r": "\u030a", "d": "\u0323", "b": "\u0331",
}
_SPECIAL = {
    "ss": "ß", "o": "ø", "O": "Ø", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ",
    "oe": "œ", "OE": "Œ", "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ",
}
_ACC = r"\\(['`^\"~=.]|[cvuHkrdb](?![A-Za-z]))\s*"
_BASE_BRACED = r"\{\s*(\\[ij]|[A-Za-z])\s*\}"
_BASE_BARE = r"(\\[ij](?![A-Za-z])|[A-Za-z])(?:(?<=\\[ij])\s+)?"
_ACCENT_FORMS = [
    re.compile(r"\{" + _ACC + _BASE_BRACED + r"\}"),   # {\'{e}}
    re.compile(r"\{" + _ACC + _BASE_BARE + r"\}"),     # {\'e}
    re.compile(_ACC + _BASE_BRACED),                    # \'{e}
    re.compile(_ACC + _BASE_BARE),                      # \'e
]
_SPEC = r"\\(ss|aa|AA|ae|AE|oe|OE|o|O|l|L)(?![A-Za-z])"
_SPECIAL_FORMS = [
    re.compile(r"\{" + _SPEC + r"\s*\}"),              # {\ss}
    re.compile(_SPEC + r"\{\}"),                        # \ss{}
    re.compile(_SPEC + r"\s*"),                         # \ss
]


def tex_accents_to_unicode(text: str) -> str:
    def repl(m):
        base = m.group(2)
        if base in ("\\i", "\\j"):
            base = base[1]
        return unicodedata.normalize("NFC", base + _COMBINING[m.group(1)])

    for pat in _ACCENT_FORMS:
        text = pat.sub(repl, text)
    for pat in _SPECIAL_FORMS:
        text = pat.sub(lambda m: _SPECIAL[m.group(1)], text)
    return text


def tex_chars(text: str) -> str:
    """Convert LaTeX character-level markup to the characters that are printed."""
    text = tex_accents_to_unicode(text)
    text = text.replace("\u00a0", " ")
    text = re.sub(r"(?<!\\)~", " ", text)
    text = re.sub(r"(?<!\\)\\[,;:! ](?![A-Za-z])", " ", text)
    text = re.sub(r"\\(?:quad|qquad|enspace|thinspace|xspace)(?![A-Za-z])", " ", text)
    text = text.replace("---", "\u2014").replace("--", "\u2013")
    text = text.replace("``", "\u201c").replace("''", "\u201d")
    text = text.replace("`", "\u2018").replace("'", "\u2019")
    text = re.sub(r"(?<!\\)\\([%&#_$])", r"\1", text)
    return unicodedata.normalize("NFC", text)


def plain(text: str) -> str:
    """Rough detex for display: characters converted, commands and braces dropped."""
    text = tex_chars(text)
    text = re.sub(r"\\[A-Za-z@]+\*?", " ", text)
    text = re.sub(r"[{}]", "", text)
    return re.sub(r"\s+", " ", text).strip()
