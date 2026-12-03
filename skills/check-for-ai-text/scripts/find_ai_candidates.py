"""List candidate AI-wording constructions in collected LaTeX prose, a plain text or
markdown file, or the Fix column of an /check-for-ai-text report.

Usage:
    python find_ai_candidates.py SOURCE [--raw] [--out FILE] [--project-root DIR]
    python find_ai_candidates.py --check-report REPORT.md

- SOURCE is normally the file written by check-for-typos/scripts/collect_tex.py, in which
  every line is prefixed `path:line: `. With --raw, SOURCE is an ordinary file (.md, .txt,
  .tex) and its own line numbers are used.
- The output (default: <project-root>/.claude/ai_text_candidates_<timestamp>.txt) groups the
  hits by rule. Each hit is `path:line: [label] ...snippet...`, with the matched text
  between >> and <<.
- The hits are CANDIDATES. Many are allowed uses ("real interest rate", "carry out", a
  correct em-dash). The reader decides each one against the rules in the user's global
  CLAUDE.md. Several rules cannot be found by pattern at all (sentence fragments, an
  inanimate subject with an agentive verb, an agent far from its verb, a future event in the
  present tense, most uses of "not"); the patterns for those are rough hints, and the full
  read-through is what finds them.
- --check-report scans the cells of the Fix / Suggested columns of a report, so that a
  proposed rewrite that itself contains a listed construction is caught before the report is
  handed to the user.
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

PREFIX_RE = re.compile(r"^(.*?):(\d+): ?(.*)$")
DASH = r"(?:(?<!-)---(?!-)|\u2014)"

# Spans that are not prose: arguments of reference-type macros, inline math.
MASK_RES = [
    re.compile(
        r"\\(?:cite[a-zA-Z]*|ref|eqref|autoref|cref|Cref|pageref|label|input|include|subfile|"
        r"includegraphics|url|href|bibliography|addbibresource|usepackage|begin|end)\*?\s*"
        r"(?:\[[^\]]*\]\s*)*\{[^}]*\}"
    ),
    re.compile(r"(?<!\\)\$[^$]*(?<!\\)\$"),
]
MD_CODE_RE = re.compile(r"`[^`]*`")

ABBREV_RE = re.compile(
    r"\b(?:e\.g|i\.e|et al|cf|vs|Fig|Figs|Eq|Eqs|Sec|No|pp|p|Dr|Mr|Mrs|Ms|Prof|St|U\.S|U\.K|approx|resp)\.",
    re.I,
)
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])[\"')}\]]*\s+(?=[A-Z\\`\"(\[])")


def R(group, label, pattern, literal=None, flags=re.I):
    return {
        "group": group,
        "label": label,
        "rx": re.compile(pattern, flags),
        "literal": re.compile(literal, re.I) if literal else None,
    }


SUBJECTS = (
    r"tables?|figures?|papers?|sections?|footnotes?|paragraphs?|sentences?|designs?|campaigns?|"
    r"models?|results?|estimates?|data|evidence|appendix|columns?|panels?|literature|approach(?:es)?|"
    r"analys[ie]s|interventions?|treatments?|tools?|stud(?:y|ies)|regressions?|specifications?|"
    r"coefficients?|beliefs?|frameworks?|experiments?|surveys?|polic(?:y|ies)|programs?|findings?|"
    r"assumptions?|proofs?|lemmas?|propositions?|equations?|algorithms?|methods?"
)
AGENTIVE = (
    r"accomplish(?:es)?|manages?\s+to|chooses?|chose|decides?|decided|converts?|suppress(?:es)?|"
    r"tries|try|tried|seeks?|sought|wants?|struggles?|aims?|attempts?|strives?|insists?|refuses?|"
    r"tells?|told|asks?|forces?|push(?:es)?|unlocks?|tackles?|grapples?|wrestles?|embraces?|"
    r"harness(?:es)?|navigates?|pays?|earns?|buys?|fights?|knows?|learns?|thinks?|believes?|"
    r"cares?|worr(?:y|ies)|hopes?|wins?|loses?|does\s+the|do\s+the"
)

RULES = [
    # 1. Filler intensifiers
    R("intensifier", "honest/honestly", r"\bhonest(?:ly|y)?\b"),
    R("intensifier", "genuine/genuinely", r"\bgenuine(?:ly)?\b",
      literal=r"genuine (?:leather|signatures?|article|banknotes?|documents?)"),
    R("intensifier", "real (filler?)", r"\breal\b",
      literal=r"real (?:numbers?|interest|terms|wages?|gdp|estate|exchange|incomes?|values?|effective|"
              r"time|world|rates?|returns?|prices?|balances?|consumption|output|growth|options?|line|"
              r"economy|sector|activity|analysis|data|stakes|money|effort|part)|in real\b|"
              r"real-(?:time|world|valued|effort)|real (?:vs\.?|versus|or) (?:simulated|nominal|hypothetical)"),
    # 2. Figurative language about what words, sentences, or arguments do
    R("figurative", "load-bearing", r"\bload[- ]bearing\b"),
    R("figurative", "does (some) work / heavy lifting",
      r"\b(?:do|does|did|doing|done)\s+(?:(?:some|more|most|much|a\s+lot|real|all|the|of|its|their|"
      r"double|heavy|any|no)\s+){0,3}(?:work|duty|lifting)\b|\bheavy\s+lifting\b"),
    R("figurative", "pays for itself / pay for it", r"\bpa(?:y|ys|id|ying)\s+for\s+(?:itself|themselves|it)\b"),
    R("figurative", "cost(s) less (of text or space?)", r"\bcosts?\s+(?:less|more|little|nothing)\b"),
    R("figurative", "earns its place", r"\bearn(?:s|ed|ing)?\s+(?:its|their|a)\s+(?:place|keep|spot)\b"),
    R("figurative", "moves the needle", r"\bmov(?:e|es|ed|ing)\s+the\s+needle\b"),
    R("figurative", "land (figurative?)", r"\bland(?:s|ed|ing)?\b",
      literal=r"land (?:use|titl\w+|reform|markets?|rights|ownership|area|plots?|holdings?|tenure|prices?|"
              r"values?|registr\w+)|(?:of|agricultural|arable|farm|own|owned|their|the|rural|urban) land\b|"
              r"landing page|landed (?:elite|gentry|property)"),
    R("figurative", "speak(s) to", r"\b(?:speak|speaks|spoke|speaking|spoken)\s+(?:directly\s+)?to\b"),
    R("figurative", "bear(s) on", r"\b(?:bear|bears|bore|bearing|borne)\s+(?:directly\s+)?(?:up)?on\b"),
    R("figurative", "pin(s) down", r"\bpin(?:s|ned|ning)?\s+(?:\w+\s+){0,2}?down\b"),
    R("figurative", "lean(s) on", r"\blean(?:s|ed|ing)?\s+(?:heavily\s+)?on\b"),
    R("figurative", "carry (abstract object?)", r"\bcarr(?:y|ies|ied|ying)\b",
      literal=r"carr(?:y|ies|ied|ying) (?:out|over|forward|a balance|balances|interest|a rate|trade)"),
    # 3. Other AI verbal tics
    R("tick", "sharper/sharpest/sharpen", r"\bsharp(?:er|est|en|ens|ened|ening)\b"),
    R("tick-related", "common AI word not listed in CLAUDE.md (Unsure at most)",
      r"\b(?:delv(?:e|es|ed|ing)|tapestry|testament|underscor(?:e|es|ed|ing)|pivotal|multifaceted|"
      r"intricate|intricacies|nuanced|seamless(?:ly)?|showcas(?:e|es|ed|ing)|realm|landscape|"
      r"foster(?:s|ed|ing)?|myriad|plethora|bolster(?:s|ed|ing)?|unpack(?:s|ed|ing)?|at\s+its\s+core|"
      r"worth\s+noting|deep\s+dive|game[- ]chang\w+)\b"),
    # 4. Inanimate subject + agentive verb (rough hint; the read-through is the check)
    R("inanimate-agent", "inanimate subject + agentive verb (hint)",
      r"\b(?:" + SUBJECTS + r")\s+(?:\w+ly\s+)?(?:" + AGENTIVE + r")\b"),
    # 5. Mystery-novel framing
    R("mystery", "clue", r"\bclues?\b"),
    R("mystery", "hint", r"\bhint(?:s|ed|ing)?\b"),
    R("mystery", "telltale", r"\btell[- ]?tale\b"),
    R("mystery", "culprit", r"\bculprits?\b"),
    R("mystery", "smoking gun", r"\bsmoking\s+gun\b"),
    R("mystery", "mystery", r"\bmyster(?:y|ies|ious|iously)\b"),
    R("mystery", "story/plot/unravel/detective",
      r"\bstory\s+(?:becomes|is|gets)\s+clear|\bplot\s+thickens|\bunravel(?:s|ed|ing|led|ling)?\b|"
      r"\bdetective\b|\bwhodunit\b"),
    # 7. Listed constructions
    R("not-just", "sentence-initial Not", r"(?:^|(?<=[.!?:;]\s))Not\b", flags=0),
    R("not-just", "sentence-initial Just", r"(?:^|(?<=[.!?:;]\s))Just\b", flags=0),
    R("x-not-y", "X, not Y", r"(?:[,;(]\s*|" + DASH + r"\s*)(?:and\s+|but\s+)?not\b"),
    R("x-not-y-related", "not X but Y / it is not X, it is Y (not listed; Unsure at most)",
      r"\bnot\b(?!\s+only)(?:\s+[^\s.;:!?]+){1,6}?\s+but\b(?!\s+also)|"
      r"\b(?:is|are|was|were)\s+not\b[^.!?]{1,80}?[;,.]\s+(?:it|this|that|they)\s+(?:is|are|was|were)\b"),
    R("rather-than", "rather than / instead of / as opposed to",
      r"\brather\s+than\b|\binstead\s+of\b|\bas\s+opposed\s+to\b"),
    R("alone", "[noun] alone", r"\balone\b",
      literal=r"let alone|stand(?:s|ing)?[- ]alone|standalone|(?:work|live|act|operate|travel|meet)\w* (?:\w+ )?alone"),
    # 9. Future events in the present tense (rough hint)
    R("future-present", "possible future event (check the tense)",
      r"\bnext\s+(?:year|month|week|wave|round|phase|step)\b|\bupcoming\b|\bgoing\s+forward\b|"
      r"\bin\s+the\s+coming\b|\buntil\s+we\s+(?:reach|have|complete)\b|\bonce\s+we\s+(?:reach|have|complete)\b|"
      r"\b(?:is|are)\s+(?:scheduled|planned|slated)\b|\bwe\s+(?:plan|intend)\s+to\b"),
    # 10. Em-dashes
    R("em-dash", "em-dash (check the use)", DASH),
    R("em-dash", "spaces around em-dash", r"\s" + DASH + r"|" + DASH + r"\s"),
    R("em-dash", "dash + just/only/simply", DASH + r"\s*(?:just|only|simply)\b"),
    R("em-dash", "dash then short fragment at sentence end", DASH + r"\s*(?:[\w'-]+\s*){1,3}[.!?](?=\s|$)"),
    R("em-dash", "dash in a heading or after a bold label",
      r"\\(?:sub)*section\*?\{[^}]*" + DASH + r"|\\(?:sub)?paragraph\*?\{[^}]*" + DASH +
      r"|\\textbf\{[^}]*\}[:.]?\s*" + DASH + r"|\\item\[[^\]]*\]\s*" + DASH +
      r"|^\s*#{1,6}\s[^\n]*(?:\u2014|\s--?\s)|\*\*[^*]+\*\*\s*(?:\u2014|--)"),
    # 8. Fragments (rough hint)
    R("fragment", "colon + one or two words (punchline?)", r":\s+(?:[A-Za-z'-]+\s*){1,2}[.!?](?=\s|$)"),
]

GROUP_ORDER = [
    "intensifier", "figurative", "tick", "tick-related", "inanimate-agent", "mystery",
    "not-just", "x-not-y", "x-not-y-related", "rather-than", "alone", "verb-no-noun", "only",
    "fragment", "future-present", "em-dash",
]

NO_RE = re.compile(r"\b([A-Za-z]+)\s+no\s+([A-Za-z]+)\b")
NO_SKIP_NEXT = {"longer", "more", "less", "later", "sooner", "matter", "one", "doubt", "means", "way", "idea"}
NO_SKIP_PREV = {
    "of", "with", "in", "at", "by", "or", "and", "to", "for", "on", "as", "that", "but", "if", "from",
    "under", "than", "yes", "because", "since", "when", "where", "while", "which", "so", "then",
}
NO_EXIST_PREV = {"is", "are", "was", "were", "be", "been", "being", "has", "have", "had", "having", "there"}

ONLY_RE = re.compile(r"\bonly\b(?:\s+(\S+))?", re.I)
ONLY_POST_NEXT = {
    "after", "when", "if", "in", "for", "on", "at", "by", "with", "to", "the", "a", "an", "among",
    "through", "because", "once", "slightly", "marginally", "partially", "partly", "about", "around",
    "half", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "from",
    "during", "under", "within", "those", "these", "this", "that", "their", "its", "his", "her",
    "some", "among", "until", "as", "via", "among", "between", "over", "per", "modestly", "weakly",
}


def mask(text, markdown=False):
    """Blank out non-prose spans, keeping the length so match positions stay valid."""
    res = MASK_RES + ([MD_CODE_RE] if markdown else [])
    for rx in res:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    return text


def snippet(text, start, end, width=70):
    a, b = max(0, start - width), min(len(text), end + width)
    s = (("..." if a > 0 else "") + text[a:start] + ">>" + text[start:end] + "<<" + text[end:b]
         + ("..." if b < len(text) else ""))
    return re.sub(r"\s+", " ", s)


def scan_line(text, markdown=False):
    """Return a list of (group, label, tag, start, end) for one line of text."""
    m = mask(text, markdown)
    hits = []
    for rule in RULES:
        # Spacing around a dash is judged on the unmasked text: a masked \input{} or \citep{}
        # next to a dash would otherwise look like a space.
        target = text if rule["label"] == "spaces around em-dash" else m
        for mt in rule["rx"].finditer(target):
            tag = ""
            if rule["literal"]:
                window = m[max(0, mt.start() - 30):mt.end() + 30]
                if rule["literal"].search(window):
                    tag = "likely literal"
            hits.append((rule["group"], rule["label"], tag, mt.start(), mt.end()))

    for mt in NO_RE.finditer(m):
        prev, nxt = mt.group(1).lower(), mt.group(2).lower()
        if nxt in NO_SKIP_NEXT or prev in NO_SKIP_PREV:
            continue
        if prev in NO_EXIST_PREV:
            hits.append(("verb-no-noun", "there is / has no [noun] (Unsure at most)", "", mt.start(), mt.end()))
        else:
            hits.append(("verb-no-noun", "[verb] no [noun]", "", mt.start(), mt.end()))

    for mt in ONLY_RE.finditer(m):
        nxt = (mt.group(1) or "").lower().strip(".,;:()")
        before = m[max(0, mt.start() - 5):mt.start()].lower()
        tags = []
        if before.rstrip().endswith("not"):
            tags.append("not only")
        if nxt in ONLY_POST_NEXT or nxt[:1].isdigit() or nxt.startswith("\\input"):
            tags.append("possibly postverbal")
        hits.append(("only", "only (every use)", ", ".join(tags), mt.start(), mt.start() + 4))

    # Sentence-level hints
    protected = ABBREV_RE.sub(lambda mm: mm.group(0)[:-1] + "\x00", m)
    pos = 0
    for sent in SENT_SPLIT_RE.split(protected):
        start = protected.find(sent, pos)
        if start < 0:
            start = pos
        pos = start + len(sent)
        n_dash = len(re.findall(DASH, sent))
        if n_dash >= 3:
            hits.append(("em-dash", f"{n_dash} em-dashes in one sentence", "", start, min(len(m), start + 60)))
        words = re.findall(r"[A-Za-z][A-Za-z'-]*", sent)
        stripped = sent.strip()
        original = text[start:start + len(sent)]
        # Skip pieces that start mid-sentence (a paragraph wrapped over several source lines)
        # and pieces whose words are mostly math or references.
        if (1 <= len(words) <= 4 and re.search(r"[.!?][\"')}\]]*$", stripped)
                and stripped[:1].isupper() and "$" not in original and "\\" not in original
                and len(re.findall(r"[A-Za-z]{2,}", m)) >= 12):
            hits.append(("fragment", "short sentence (fragment?)", "", start, start + len(sent.rstrip())))
    return hits


def read_source(path, raw):
    """Yield (file, line_no, text)."""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    if raw:
        for n, line in enumerate(lines, 1):
            if line.strip():
                yield str(path), n, line
        return
    for line in lines:
        if line.startswith("===="):
            continue
        mt = PREFIX_RE.match(line)
        if mt:
            yield mt.group(1), int(mt.group(2)), mt.group(3)


def run_scan(args):
    src = Path(args.source)
    if not src.exists():
        sys.exit(f"ERROR: {src} not found")
    markdown = args.raw and src.suffix.lower() in {".md", ".markdown"}
    project_root = Path(args.project_root).resolve()
    out_path = Path(args.out) if args.out else project_root / ".claude" / f"ai_text_candidates_{datetime.now():%Y%m%d_%H%M%S}.txt"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    by_group = {g: [] for g in GROUP_ORDER}
    n_lines = 0
    for fname, n, text in read_source(src, args.raw):
        n_lines += 1
        for group, label, tag, s, e in scan_line(text, markdown):
            tag_txt = f" ({tag})" if tag else ""
            by_group.setdefault(group, []).append(f"{fname}:{n}: [{label}]{tag_txt} {snippet(text, s, e)}")

    out = [
        f"AI-wording candidates for {src}",
        f"Lines scanned: {n_lines}",
        "Every line below is a candidate to be judged against the rules; it is not a finding.",
        "",
        "Counts by rule group:",
    ]
    for g in GROUP_ORDER:
        out.append(f"  {g}: {len(by_group[g])}")
    for g in GROUP_ORDER:
        out.append("")
        out.append(f"==== {g} ({len(by_group[g])}) ====")
        out.extend(by_group[g])
    out_path.write_text("\n".join(out) + "\n", encoding="utf-8")

    print(f"Wrote {out_path} ({n_lines} lines scanned)")
    for g in GROUP_ORDER:
        print(f"  {g}: {len(by_group[g])}")


def split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip())
    if cells and not cells[0].strip():
        cells = cells[1:]
    if cells and not cells[-1].strip():
        cells = cells[:-1]
    return [c.strip() for c in cells]


def run_check_report(report):
    path = Path(report)
    if not path.exists():
        sys.exit(f"ERROR: {path} not found")
    section, header, total = "", None, 0
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if line.startswith("## "):
            section, header = line[3:].strip(), None
            continue
        if not line.lstrip().startswith("|"):
            header = None if not line.strip() else header
            continue
        cells = split_row(line)
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        col = next((i for i, h in enumerate(header) if h in {"fix", "suggested"}), None)
        if col is None or col >= len(cells):
            continue
        fix = cells[col].replace("\\|", "|").strip().strip("`").strip()
        where = f"{cells[0]} {re.sub(r'[^0-9,]', '', cells[1].split(']')[0]) if len(cells) > 1 else ''}".strip()
        for group, label, tag, s, e in scan_line(fix):
            tag_txt = f" ({tag})" if tag else ""
            print(f"report line {n} [{section}] {where}: [{group}: {label}]{tag_txt} {snippet(fix, s, e, 50)}")
            total += 1
    print(f"{total} candidate(s) in the Fix/Suggested cells of {path.name}. "
          "Judge each one; a preverbal 'only' or a literal use is fine.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", help="collected source file (or any text file with --raw)")
    ap.add_argument("--raw", action="store_true", help="SOURCE is an ordinary file without path:line: prefixes")
    ap.add_argument("--out", help="output file (default: <project-root>/.claude/ai_text_candidates_<timestamp>.txt)")
    ap.add_argument("--project-root", default=".")
    ap.add_argument("--check-report", metavar="REPORT", help="scan the Fix/Suggested cells of a report")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    if args.check_report:
        run_check_report(args.check_report)
    elif args.source:
        run_scan(args)
    else:
        ap.error("give SOURCE or --check-report REPORT")


if __name__ == "__main__":
    main()
