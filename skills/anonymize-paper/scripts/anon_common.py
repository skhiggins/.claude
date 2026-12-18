"""Shared helpers for the anonymize-paper scripts: generic patterns for identifying
information, LaTeX comment stripping, balanced-brace matching, and term handling."""

import json
import re
from pathlib import Path

# Generic patterns, by category. All are matched case-insensitively except those in CASE_SENSITIVE.
GENERIC_PATTERNS = {
    "registry": [
        r"AEARCTR-?\d+",
        r"socialscienceregistry",
        r"clinicaltrials\.gov",
        r"\bNCT\d{8}\b",
        r"\bISRCTN\d+",
        r"aspredicted",
        r"\bosf\.io",
        r"egap\.org",
        r"\bRIDIE\b",
        r"pre-?regist\w*",
        r"pre-?analysis plan",
    ],
    "irb": [
        r"\bIRB\b",
        r"institutional review board",
        r"ethic(s|al) (committee|approval|review|board)",
        r"human subjects (committee|approval|review|protection)",
    ],
    "acknowledgment": [
        r"\bgrateful\b",
        r"\bwe thank\b",
        r"\bI thank\b",
        r"\backnowledg\w*",
        r"research assistance",
        r"financial support",
        r"\bfunding from\b",
        r"\bfunded by\b",
        r"\bsupported by (the|a grant|grants?)\b",
        r"\bgrants? (number|no\.?|#)",
    ],
    "self-reference": [
        r"\b(our|my) (own )?(previous|prior|earlier|companion|related|other|ongoing) (work|paper|papers|study|studies|research|project)",
        r"\bcompanion paper\b",
        r"\bas (we|I) (show|showed|document|documented|argue|argued|discuss|discussed) in\b",
        r"\b(we|I) (have )?previously\b",
    ],
    "hosting-link": [
        r"github\.(com|io)",
        r"gitlab\.com",
        r"dropbox\.com",
        r"sites\.google\.com",
        r"drive\.google\.com",
        r"docs\.google\.com",
        r"dataverse",
        r"openicpsr",
        r"zenodo\.org",
        r"overleaf\.com",
    ],
}
CASE_SENSITIVE = {r"\bIRB\b", r"\bRIDIE\b", r"\bNCT\d{8}\b", r"\bI thank\b"}


def compiled_generic():
    out = []
    for cat, pats in GENERIC_PATTERNS.items():
        for p in pats:
            flags = 0 if p in CASE_SENSITIVE else re.IGNORECASE
            out.append((cat, re.compile(p, flags)))
    return out


def term_regex(term):
    """Regex for a literal term: case-insensitive, flexible whitespace, word boundaries
    where the term starts or ends with a word character."""
    parts = [re.escape(p) for p in term.split()]
    body = r"[\s~]+".join(parts)
    pre = r"(?<![A-Za-z0-9])" if term[:1].isalnum() else ""
    post = r"(?![A-Za-z0-9])" if term[-1:].isalnum() else ""
    return re.compile(pre + body + post, re.IGNORECASE)


def strip_comment(line):
    """Return the line without its TeX comment (an unescaped % and what follows)."""
    i = 0
    while True:
        j = line.find("%", i)
        if j == -1:
            return line
        if j > 0 and line[j - 1] == "\\":
            i = j + 1
            continue
        return line[:j]


def strip_comments_keep_offsets(text):
    """Blank out comments with spaces so that character offsets and line numbers are unchanged."""
    out = []
    for line in text.split("\n"):
        kept = strip_comment(line)
        out.append(kept + " " * (len(line) - len(kept)))
    return "\n".join(out)


def match_brace(text, open_idx):
    """Given the index of a '{', return the index of its matching '}', or -1."""
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def command_groups(text, command):
    """Yield (start, end, content) for each \\command{...} in text (comments should
    already be blanked). Optional [..] arguments before the brace are skipped."""
    pat = re.compile(r"\\" + command + r"(?![A-Za-z])\s*(?:\[[^\]]*\]\s*)*\{")
    for m in pat.finditer(text):
        open_idx = m.end() - 1
        close = match_brace(text, open_idx)
        if close != -1:
            yield m.start(), close + 1, text[open_idx + 1:close]


def load_terms(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: list(v) for k, v in data.items()}


def flat_terms(terms):
    seen = []
    for key in ("names", "affiliations", "emails", "identifiers", "extra"):
        for t in terms.get(key, []):
            t = t.strip()
            if t and t.lower() not in (s.lower() for s in seen):
                seen.append(t)
    return seen
