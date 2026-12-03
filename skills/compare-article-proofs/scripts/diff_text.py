"""Token-level diff of the submitted text against the proof text.

usage: python diff_text.py SUBMITTED PROOF OUT.md [--context N] [--drop-line-regex REGEX ...]

SUBMITTED and PROOF are either
  * two .norm.txt files written by prep_tex.py (segments marked "@@@ SEGMENT name"), or
  * two text files written by the read-pdf converter (pages marked "===== [page N of M] =====").
The two inputs must be of the same kind.

Every token counts: words, numbers, punctuation, LaTeX commands, paragraph breaks (tex input)
and the presence or absence of a space before a token. Each difference becomes a numbered hunk
with context and tags:
  number    a digit is involved ("number,digit-grouping": same digits, thousands separator differs)
  text      a word is involved
  punct     only punctuation differs
  spacing   same characters, different spacing (e.g., "0.79." against "0.79 .")
  case      same letters, different capitalization
  markup    only LaTeX commands or braces differ (tex input)
  parbreak  a paragraph break was added or removed (tex input)
Blocks that were moved (floats, footnotes) are paired and diffed internally under "Moved blocks".

For PDF text, lines that recur at the top or bottom of many pages (running heads, page numbers)
are dropped automatically and listed; --drop-line-regex drops further lines (use it for margin
line numbers only if no table cell can match the pattern).
"""

import argparse
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

TOKEN = re.compile(
    r"""
    \\[A-Za-z]*(?:cite|ref|includegraphics)[A-Za-z]*\*?(?:\[[^\]]*\])*\{[^{}\s]*\}
  | \\[A-Za-z@]+\*?
  | \\.
  | \d+(?:[.,]\d+)*
  | [^\W\d_]+(?:[\u2019'\-\u2010][^\W\d_]+)*
  | \S
""",
    re.X,
)
SEG = re.compile(r"^@@@ SEGMENT (.+?)\s*$")
PAGE = re.compile(r"^===== \[page (\d+) of \d+\] =====\s*$")
SRC = re.compile(r"^===== \[source: .*\] =====\s*$")
HEADING = re.compile(r"^\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?")
PAR = "\u00b6"
L, R = "\u27e6", "\u27e7"


class Tok:
    __slots__ = ("text", "space", "line", "page")

    def __init__(self, text, space, line, page=None):
        self.text, self.space, self.line, self.page = text, space, line, page


def is_ctrl_word(t):
    return len(t) > 1 and t[0] == "\\" and (t[1].isalpha() or t[1] == "@")


def is_markup(t):
    return is_ctrl_word(t) or t in "{}[]" or t == PAR


def keys(toks):
    out = []
    prev = None
    for t in toks:
        sig = t.space
        if prev is None or prev.text == PAR or t.text == PAR:
            sig = False
        elif is_ctrl_word(prev.text) or prev.text == "{" or t.text == "}":
            sig = False
        out.append(("\u2423" + t.text) if sig else t.text)
        prev = t
    return out


def tokenize_line(text, line_no, page=None):
    toks = []
    for m in TOKEN.finditer(text):
        space = m.start() == 0 or text[m.start() - 1].isspace()
        toks.append(Tok(m.group(0), space, line_no, page))
    return toks


# ---------------------------------------------------------------------------
# Reading inputs
# ---------------------------------------------------------------------------

def read_segments(path):
    """Return ordered dict name -> list of (line_no, text) for a .norm.txt file."""
    segs = {}
    cur = None
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = SEG.match(line)
        if m:
            cur = m.group(1)
            segs[cur] = []
        elif cur is not None and line.strip():
            segs[cur].append((i, line))
    return segs


def tokens_tex(lines):
    toks = []
    for no, text in lines:
        toks += tokenize_line(text, no)
        toks.append(Tok(PAR, True, no))
    return toks


def read_pdf_text(path, drop_regexes):
    """Return list of pages; each page is a list of (line_no, text)."""
    pages = []
    cur = None
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if SRC.match(line):
            continue
        m = PAGE.match(line)
        if m:
            cur = (int(m.group(1)), [])
            pages.append(cur)
            continue
        if cur is None:
            cur = (1, [])
            pages.append(cur)
        s = unicodedata.normalize("NFKC", line).replace("\u2212", "-").replace("\u00ad", "").strip()
        if s and not any(r.search(s) for r in drop_regexes):
            cur[1].append((i, s))
    return pages


def drop_running_lines(pages, log):
    """Drop lines that recur (digits aside) among the first/last three lines of many pages."""
    count = Counter()
    for _, lines in pages:
        edge = lines[:3] + lines[-3:] if len(lines) > 6 else lines
        for pat in {re.sub(r"\d+", "#", t) for _, t in edge}:
            count[pat] += 1
    need = max(3, int(0.4 * len(pages)))
    running = {p for p, c in count.items() if c >= need}
    for p in sorted(running):
        log.append(f"dropped running line pattern ({count[p]} pages): {p!r}")
    out = []
    for no, lines in pages:
        keep = []
        for idx, (ln, t) in enumerate(lines):
            at_edge = idx < 3 or idx >= len(lines) - 3
            if at_edge and re.sub(r"\d+", "#", t) in running:
                continue
            keep.append((ln, t))
        out.append((no, keep))
    return out


WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def tokens_pdf(pages, vocab):
    """Join lines (undoing end-of-line hyphenation with the help of vocab) and tokenize."""
    toks = []
    carry = None  # (fragment before a line-end hyphen, line_no, page)
    for page_no, lines in pages:
        for ln, text in lines:
            if carry is not None:
                frag, cln, cpg = carry
                m = re.match(r"[^\W\d_]+", text)
                if m:
                    nxt = m.group(0)
                    joined = frag + nxt
                    hyph = frag + "-" + nxt
                    use = joined if (joined.lower() in vocab or hyph.lower() not in vocab) else hyph
                    text = use + text[m.end():]
                else:
                    text = frag + "-" + text
                carry = None
            m = re.search(r"([^\W\d_]+)-$", text)
            if m and re.search(r"[^\W\d_]{2,}-$", text):
                carry = (m.group(1), ln, page_no)
                text = text[: m.start()].rstrip()
            line_toks = tokenize_line(text, ln, page_no)
            if toks and line_toks and toks[-1].text in ("\u2014", "\u2013", "/"):
                line_toks[0].space = False
            toks += line_toks
    if carry is not None:
        toks += tokenize_line(carry[0] + "-", carry[1], carry[2])
    return toks


def build_vocab(*page_sets):
    vocab = set()
    for pages in page_sets:
        for _, lines in pages:
            for _, text in lines:
                body = re.sub(r"[^\W\d_]+-$", "", text)
                for m in WORD.finditer(body):
                    vocab.add(m.group(0).lower())
    return vocab


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

def opcodes(ka, kb):
    """Opcodes for the two key lists, with replace blocks refined by an exact matcher."""
    sm = SequenceMatcher(None, ka, kb, autojunk=len(kb) > 400)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and (i2 - i1) * (j2 - j1) <= 20_000_000 and (i2 - i1) + (j2 - j1) > 2:
            sub = SequenceMatcher(None, ka[i1:i2], kb[j1:j2], autojunk=False)
            for t, a1, a2, b1, b2 in sub.get_opcodes():
                out.append((t, i1 + a1, i1 + a2, j1 + b1, j1 + b2))
        else:
            out.append((tag, i1, i2, j1, j2))
    return out


def detok(toks):
    s = []
    for k, t in enumerate(toks):
        if k and t.space:
            s.append(" ")
        s.append(t.text)
    return "".join(s)


def classify(a, b):
    ta, tb = [t.text for t in a], [t.text for t in b]
    sa, sb = "".join(ta), "".join(tb)
    alltoks = ta + tb
    if sa == sb:
        tags = ["spacing"]
    elif sa.lower() == sb.lower():
        tags = ["case"]
    elif all(t == PAR for t in alltoks):
        tags = ["parbreak"]
    elif all(is_markup(t) for t in alltoks):
        tags = ["markup"]
    elif all(is_markup(t) or not any(c.isalnum() for c in t) for t in alltoks):
        tags = ["punct"]
    else:
        tags = ["text"]
    if any(c.isdigit() for t in alltoks if not is_ctrl_word(t) for c in t) and tags != ["spacing"]:
        tags.insert(0, "number")
        if len(ta) == 1 and len(tb) == 1 and ta[0].replace(",", "") == tb[0].replace(",", ""):
            tags = ["number", "digit-grouping"]
    return tags


class Hunk:
    def __init__(self, seg, a, b, i1, i2, j1, j2):
        self.seg, self.a, self.b = seg, a, b
        self.i1, self.i2, self.j1, self.j2 = i1, i2, j1, j2
        self.tags = classify(a[i1:i2], b[j1:j2])
        self.id = None

    def sides(self):
        return self.a[self.i1:self.i2], self.b[self.j1:self.j2]

    def render(self, ctx):
        def side(toks, x1, x2):
            pre = toks[max(0, x1 - ctx):x1]
            mid = toks[x1:x2]
            post = toks[x2:x2 + ctx]
            lead = " " if (mid and mid[0].space) or (not mid and post and post[0].space) else ""
            s = detok(pre) + lead + L + detok(mid) + R
            if post:
                s += (" " if post[0].space else "") + detok(post)
            return s

        return side(self.a, self.i1, self.i2), side(self.b, self.j1, self.j2)

    def where(self, toks, x1, x2, label):
        if not toks:
            return f"{label}:-"
        t = toks[min(x1, len(toks) - 1)]
        s = f"{label}:L{t.line}"
        if t.page is not None:
            s += f" p{t.page}"
        return s


def diff_pair(seg, a, b, hunks, movers, min_move):
    ka, kb = keys(a), keys(b)
    for tag, i1, i2, j1, j2 in opcodes(ka, kb):
        if tag == "equal":
            continue
        na, nb = i2 - i1, j2 - j1
        if na >= min_move and nb == 0:
            movers["del"].append((seg, a, i1, i2))
        elif nb >= min_move and na == 0:
            movers["ins"].append((seg, b, j1, j2))
        elif na >= min_move and nb >= min_move and \
                SequenceMatcher(None, ka[i1:i2], kb[j1:j2], autojunk=False).ratio() < 0.3:
            movers["del"].append((seg, a, i1, i2))
            movers["ins"].append((seg, b, j1, j2))
        else:
            hunks.append(Hunk(seg, a, b, i1, i2, j1, j2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("submitted")
    ap.add_argument("proof")
    ap.add_argument("out")
    ap.add_argument("--context", type=int, default=10)
    ap.add_argument("--min-move", type=int, default=12)
    ap.add_argument("--drop-line-regex", action="append", default=[])
    args = ap.parse_args()
    pa, pb = Path(args.submitted), Path(args.proof)
    head_a = pa.read_text(encoding="utf-8", errors="replace")[:20000]
    head_b = pb.read_text(encoding="utf-8", errors="replace")[:20000]
    tex_a, tex_b = "@@@ SEGMENT" in head_a, "@@@ SEGMENT" in head_b
    if tex_a != tex_b:
        sys.exit("error: one input has @@@ SEGMENT markers and the other does not")
    log = []
    seg_a, seg_b = {}, {}
    headings = {}
    if tex_a:
        ra, rb = read_segments(pa), read_segments(pb)
        ra.pop("bibliography", None)
        rb.pop("bibliography", None)
        seg_a = {n: tokens_tex(lines) for n, lines in ra.items()}
        seg_b = {n: tokens_tex(lines) for n, lines in rb.items()}
        for side, r in (("S", ra), ("P", rb)):
            for name, lines in r.items():
                if not name.startswith("body"):
                    continue
                for no, text in lines:
                    if HEADING.match(text):
                        headings[(side, no)] = re.sub(r"\s+", " ", text)[:70]
    else:
        drops = [re.compile(x) for x in args.drop_line_regex]
        pga = drop_running_lines(read_pdf_text(pa, drops), log)
        pgb = drop_running_lines(read_pdf_text(pb, drops), log)
        vocab = build_vocab(pga, pgb)
        seg_a = {"document": tokens_pdf(pga, vocab)}
        seg_b = {"document": tokens_pdf(pgb, vocab)}

    # pair segments: by name, then leftover floats by caption similarity
    pairs = [(n, n) for n in seg_a if n in seg_b]
    left_a = [n for n in seg_a if n not in seg_b]
    left_b = [n for n in seg_b if n not in seg_a]
    cands = []
    for x in left_a:
        for y in left_b:
            sx = {t.text for t in seg_a[x][:80]}
            sy = {t.text for t in seg_b[y][:80]}
            if sx and sy:
                cands.append((len(sx & sy) / len(sx | sy), x, y))
    for score, x, y in sorted(cands, reverse=True):
        if score >= 0.3 and x in left_a and y in left_b:
            pairs.append((x, y))
            left_a.remove(x)
            left_b.remove(y)
            log.append(f"paired by similarity ({score:.2f}): submitted '{x}' with proof '{y}'")

    hunks = []
    movers = {"del": [], "ins": []}
    seg_stats = []
    for x, y in pairs:
        before = len(hunks)
        nm = len(movers["del"]) + len(movers["ins"])
        name = x if x == y else f"{x} / {y}"
        diff_pair(name, seg_a[x], seg_b[y], hunks, movers, args.min_move)
        seg_stats.append((name, len(seg_a[x]), len(seg_b[y]), len(hunks) - before,
                          len(movers["del"]) + len(movers["ins"]) - nm))
    for x in left_a:
        movers["del"].append((x, seg_a[x], 0, len(seg_a[x])))
    for y in left_b:
        movers["ins"].append((y, seg_b[y], 0, len(seg_b[y])))

    # pair moved blocks
    moved = []
    used_ins = set()
    scored = []
    for di, (sd, ta, i1, i2) in enumerate(movers["del"]):
        ka = keys(ta[i1:i2])
        sa = set(ka)
        for ii, (si, tb, j1, j2) in enumerate(movers["ins"]):
            kb = keys(tb[j1:j2])
            sb = set(kb)
            if len(sa & sb) < 0.4 * min(len(sa), len(sb)):
                continue
            r = SequenceMatcher(None, ka, kb, autojunk=len(kb) > 400).ratio()
            if r >= 0.5:
                scored.append((r, di, ii))
    used_del = set()
    for r, di, ii in sorted(scored, reverse=True):
        if di in used_del or ii in used_ins:
            continue
        used_del.add(di)
        used_ins.add(ii)
        sd, ta, i1, i2 = movers["del"][di]
        si, tb, j1, j2 = movers["ins"][ii]
        sub_a, sub_b = ta[i1:i2], tb[j1:j2]
        inner = []
        inner_movers = {"del": [], "ins": []}
        diff_pair(f"moved: {sd} -> {si}", sub_a, sub_b, inner, inner_movers, 10 ** 9)
        moved.append((r, sd, si, sub_a, sub_b, inner))
    for di, (sd, ta, i1, i2) in enumerate(movers["del"]):
        if di not in used_del:
            hunks.append(Hunk(sd, ta, [], i1, i2, 0, 0))
            hunks[-1].tags.append("only-in-submitted")
    for ii, (si, tb, j1, j2) in enumerate(movers["ins"]):
        if ii not in used_ins:
            hunks.append(Hunk(si, [], tb, 0, 0, j1, j2))
            hunks[-1].tags.append("only-in-proof")

    all_hunks = list(hunks) + [h for m in moved for h in m[5]]
    for n, h in enumerate(all_hunks, 1):
        h.id = f"H{n:04d}"

    # repeated patterns
    patt = defaultdict(list)
    for h in all_hunks:
        a, b = h.sides()
        if len(a) <= 6 and len(b) <= 6:
            patt[(detok(a), detok(b), ",".join(h.tags))].append(h.id)

    # number multisets
    num_a, num_b = Counter(), Counter()
    counted = [(t, num_a) for n, t in seg_a.items() if n != "frontmatter"] +               [(t, num_b) for n, t in seg_b.items() if n != "frontmatter"]
    for toks, c in counted:
        for t in toks:
            if t.text[0].isdigit():
                c[t.text] += 1
    num_diff = sorted((n for n in set(num_a) | set(num_b) if num_a[n] != num_b[n]),
                      key=lambda s: (len(s), s))

    tag_count = Counter(t for h in all_hunks for t in h.tags)
    out = []
    w = out.append
    w(f"# Text diff: submitted vs proof ({'tex' if tex_a else 'pdf text'} input)")
    w("")
    w(f"- submitted: {pa}")
    w(f"- proof: {pb}")
    w(f"- hunks: {len(all_hunks)}; moved blocks: {len(moved)}")
    w("- hunks by tag: " + ", ".join(f"{k} {v}" for k, v in sorted(tag_count.items())))
    for line in log:
        w(f"- {line}")
    w("")
    w("## Segments")
    w("")
    w("| segment | submitted tokens | proof tokens | hunks | unmatched blocks |")
    w("|---|---|---|---|---|")
    for name, na, nb, nh, nmv in seg_stats:
        w(f"| {name} | {na} | {nb} | {nh if nh else '0 (identical)' if not nmv else 0} | {nmv} |")
    for x in left_a:
        w(f"| {x} | {len(seg_a[x])} | (no counterpart) | | |")
    for y in left_b:
        w(f"| {y} | (no counterpart) | {len(seg_b[y])} | | |")
    w("")
    w("## Repeated patterns (3 or more hunks)")
    w("")
    w("| count | submitted | proof | tags | hunks |")
    w("|---|---|---|---|---|")
    for (sa, sb, tags), ids in sorted(patt.items(), key=lambda kv: -len(kv[1])):
        if len(ids) >= 3:
            shown = " ".join(ids[:40]) + (" ..." if len(ids) > 40 else "")
            w(f"| {len(ids)} | `{sa}` | `{sb}` | {tags} | {shown} |")
    w("")
    w("## Numbers whose counts differ (whole document; front matter and bibliography excluded)")
    w("")
    if num_diff:
        w("| number | times in submitted | times in proof |")
        w("|---|---|---|")
        for n in num_diff:
            w(f"| {n} | {num_a[n]} | {num_b[n]} |")
    else:
        w("None: every number occurs the same number of times in both.")
    w("")
    w("## Hunks")
    cur = None
    for h in hunks:
        if h.seg != cur:
            cur = h.seg
            w("")
            w(f"### {cur}")
        emit(w, h, args.context, headings)
    w("")
    w("## Moved blocks")
    for n, (r, sd, si, sub_a, sub_b, inner) in enumerate(moved, 1):
        w("")
        la = f"L{sub_a[0].line}" + (f" p{sub_a[0].page}" if sub_a[0].page is not None else "")
        lb = f"L{sub_b[0].line}" + (f" p{sub_b[0].page}" if sub_b[0].page is not None else "")
        w(f"### M{n:03d}: submitted {sd} {la} -> proof {si} {lb} "
          f"({len(sub_a)} / {len(sub_b)} tokens, similarity {r:.2f}, {len(inner)} internal hunks)")
        w(f"  starts: {detok(sub_a[:14])}")
        for h in inner:
            emit(w, h, args.context, headings)
    Path(args.out).write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    print(f"hunks: {len(all_hunks)}; moved blocks: {len(moved)}")
    print("by tag: " + ", ".join(f"{k} {v}" for k, v in sorted(tag_count.items())))
    print(f"numbers whose counts differ: {len(num_diff)}")
    for line in log:
        print(line)


def emit(w, h, ctx, headings):
    sa, sb = h.render(ctx)
    loc = h.where(h.a, h.i1, h.i2, "S") + " " + h.where(h.b, h.j1, h.j2, "P")
    head = ""
    if h.b and headings and h.seg.startswith(("body", "moved: body")):
        line = h.b[min(h.j1, len(h.b) - 1)].line
        prior = [no for (side, no) in headings if side == "P" and no <= line]
        if prior:
            head = " | " + headings[("P", max(prior))]
    w("")
    w(f"{h.id} [{','.join(h.tags)}] {loc}{head}")
    w(f"  S: {sa}")
    w(f"  P: {sb}")


if __name__ == "__main__":
    main()
