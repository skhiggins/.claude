"""Put the submitted reference list and the proof reference list side by side, entry by entry.

usage: python compare_refs.py --bbl SUBMITTED.bbl --proof-tex PROOF.flat.tex --out REFS.md
                              [--bib FILE.bib ...] [--map RULES.txt]
                              [--submitted-flat SUBMITTED.flat.tex]

--bbl            the .bbl produced by compiling the submitted version: the reference list as we
                 submitted it (what the submitted PDF prints).
--proof-tex      the proof source (use the .flat.tex written by prep_tex.py). Its reference list
                 is read either as BibTeX-style entries (@article{key, ...}, as in Elsevier proof
                 exports) or as \\bibitem entries.
--bib            the submitted .bib file(s); used to show our own fields next to the proof's.
--map            the proof-side map file used with prep_tex.py; its rules are applied to the
                 proof source before the reference list is read.
--submitted-flat used to list which keys the text cites.

Entries are matched by citation key. For each entry the output shows the submitted entry as
printed, the proof entry, and mechanical flags: a proof value (year, volume, issue, pages, DOI,
author surname, title) that does not occur in the submitted entry, or a submitted value that
does not occur in the proof entry. Flags are prompts for a human-style read of both entries;
an entry without flags still has to be read. Journal-name abbreviation and other formatting are
never flagged.
"""

import argparse
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from texutil import match_brace, plain, strip_comments, unwrap_macro  # noqa: E402
from prep_tex import read_rules, apply_rules  # noqa: E402

CITE = re.compile(r"\\[A-Za-z]*cite[A-Za-z]*\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]*)\}")
SHOW = ["author", "editor", "year", "title", "journal", "booktitle", "volume", "number",
        "pages", "publisher", "institution", "organization", "series", "type", "edition",
        "address", "howpublished", "note", "doi", "url", "eprint"]


def norm(s):
    s = unicodedata.normalize("NFKD", plain(s))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\- ]+", " ", s)).strip()


def parse_fields(body):
    fields = {}
    i = 0
    n = len(body)
    name_re = re.compile(r"\s*,?\s*([A-Za-z_][\w\-]*)\s*=\s*")
    while i < n:
        m = name_re.match(body, i)
        if not m:
            nxt = body.find(",", i)
            if nxt == -1:
                break
            i = nxt + 1
            continue
        name = m.group(1).lower()
        i = m.end()
        if i < n and body[i] == "{":
            e = match_brace(body, i)
            if e == -1:
                break
            val = body[i + 1:e - 1]
            i = e
        elif i < n and body[i] == '"':
            j = i + 1
            depth = 0
            while j < n and not (body[j] == '"' and depth == 0):
                depth += body[j] == "{"
                depth -= body[j] == "}"
                j += 1
            val = body[i + 1:j]
            i = j + 1
        else:
            j = body.find(",", i)
            j = n if j == -1 else j
            val = body[i:j]
            i = j
        fields.setdefault(name, re.sub(r"\s+", " ", val).strip())
    return fields


def parse_bibtex(text):
    entries = {}
    for m in re.finditer(r"@([A-Za-z]+)\s*\{\s*([^,\s{}]+)\s*,", text):
        typ = m.group(1).lower()
        if typ in ("preamble", "string", "comment"):
            continue
        open_idx = text.index("{", m.start())
        e = match_brace(text, open_idx)
        if e == -1:
            continue
        fields = parse_fields(text[m.end():e - 1])
        fields["_type"] = typ
        entries.setdefault(m.group(2), fields)
    return entries


def parse_bibitems(text):
    entries = {}
    text = strip_comments(text)
    text = unwrap_macro(text, "bibinfo", 1, keep=True)   # \bibinfo{field}{value} -> value
    text = unwrap_macro(text, "href", 1, keep=True)      # \href{url}{text} -> text
    parts = re.split(r"\\bibitem(?![A-Za-z])", text)
    for part in parts[1:]:
        i = 0
        while i < len(part) and part[i].isspace():
            i += 1
        if i < len(part) and part[i] == "[":
            e = match_brace(part, i, "[", "]")
            i = e if e != -1 else i
        while i < len(part) and part[i].isspace():
            i += 1
        if i >= len(part) or part[i] != "{":
            continue
        e = match_brace(part, i)
        key = part[i + 1:e - 1].strip()
        body = part[e:]
        body = body.split("\\end{thebibliography}")[0]
        entries.setdefault(key, re.sub(r"\s+", " ", plain(body.replace("\\newblock", " "))).strip())
    return entries


def cited_keys(text):
    keys = []
    for m in CITE.finditer(text):
        for k in m.group(1).split(","):
            k = k.strip()
            if k and k != "*" and "#" not in k and k not in keys:
                keys.append(k)
    return keys


def surnames(author_field):
    out = []
    for a in re.split(r"\s+and\s+", author_field):
        a = a.strip()
        if not a:
            continue
        last = a.split(",")[0] if "," in a else (a[a.rfind("{"):] if a.endswith("}") else a.split()[-1])
        out.append(norm(last))
    return [s for s in out if s]


def flags_for(sub_text, sub_fields, proof_fields):
    """Mechanical checks between one submitted entry (printed text + bib fields) and the proof fields."""
    out = []
    nsub = norm(sub_text)
    nsub_nospace = nsub.replace(" ", "")
    for f in ("year", "volume", "number", "pages", "doi"):
        v = proof_fields.get(f)
        if v and norm(v).replace(" ", "") not in nsub_nospace:
            out.append(f"proof {f} `{plain(v)}` does not occur in the submitted entry")
    if proof_fields.get("author"):
        pa = surnames(proof_fields["author"])
        miss = [s for s in pa if s.replace(" ", "") not in nsub_nospace]
        if miss:
            out.append("proof author surname(s) not in the submitted entry: " + ", ".join(miss))
        if sub_fields and sub_fields.get("author"):
            sa = surnames(sub_fields["author"])
            if len(sa) != len(pa):
                out.append(f"number of authors differs: {len(sa)} in our .bib, {len(pa)} in the proof")
            elif sa != pa:
                out.append("author surnames or their order differ from our .bib: "
                           + "; ".join(sa) + " | proof: " + "; ".join(pa))
    if proof_fields.get("title") and norm(proof_fields["title"]).replace(" ", "") not in nsub_nospace:
        out.append("proof title does not occur verbatim (ignoring case and punctuation) in the submitted entry")
    if sub_fields:
        for f in ("year", "volume", "number", "pages"):
            v = sub_fields.get(f)
            if not v:
                continue
            nv = norm(v).replace(" ", "")
            printed = nv in nsub_nospace
            pv = norm(proof_fields.get(f, "")).replace(" ", "")
            if printed and pv != nv:
                everywhere = norm(" ".join(x for k, x in proof_fields.items() if not k.startswith("_")))
                if proof_fields.get(f):
                    out.append(f"submitted {f} `{plain(v)}` is printed in our entry; proof {f} is `{plain(proof_fields[f])}`")
                elif nv not in everywhere.replace(" ", ""):
                    out.append(f"submitted {f} `{plain(v)}` is printed in our entry; it occurs nowhere in the proof entry")
    return out


HIDE = {"abstract", "keywords", "file", "langid", "annotation", "shorttitle", "urldate", "month",
        "issn", "isbn", "copyright", "language", "mypattern", "serialno"}


def fmt_fields(fields, extras=True):
    parts = []
    for f in SHOW:
        if fields.get(f):
            parts.append(f"{f} = {plain(fields[f])}")
    if extras:  # publisher-specific fields are shown too: they may hold what is printed
        for k in fields:
            if k not in SHOW and k not in HIDE and not k.startswith("_"):
                parts.append(f"{k} = {plain(fields[k])}")
    return "; ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bbl", required=True)
    ap.add_argument("--proof-tex", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bib", action="append", default=[])
    ap.add_argument("--map")
    ap.add_argument("--submitted-flat")
    args = ap.parse_args()

    sub_list = parse_bibitems(Path(args.bbl).read_text(encoding="utf-8", errors="replace"))
    sub_bib = {}
    for b in args.bib:
        for k, v in parse_bibtex(Path(b).read_text(encoding="utf-8", errors="replace")).items():
            if k in sub_list:
                sub_bib.setdefault(k, v)

    proof_src = Path(args.proof_tex).read_text(encoding="utf-8", errors="replace")
    if args.map:
        proof_src = apply_rules(proof_src, read_rules(args.map), [])
    proof_entries = parse_bibtex(proof_src)
    proof_kind = "fields"
    if not proof_entries:
        proof_entries = parse_bibitems(proof_src)
        proof_kind = "text"
    if not proof_entries:
        sys.exit("error: no reference entries found in the proof source (neither @type{key, ...} nor \\bibitem)")

    # citations in running text: strip the reference list itself before scanning
    proof_text = re.sub(r"\\begin\{(bibwrite|thebibliography)\}.*?\\end\{\1\}", " ", proof_src, flags=re.S)
    proof_cited = cited_keys(proof_text)
    sub_cited = cited_keys(Path(args.submitted_flat).read_text(encoding="utf-8", errors="replace")) \
        if args.submitted_flat else []

    out = []
    w = out.append
    w("# Reference lists side by side")
    w("")
    w(f"- submitted list (.bbl): {len(sub_list)} entries")
    w(f"- proof list: {len(proof_entries)} entries (read as {proof_kind})")
    only_sub = [k for k in sub_list if k not in proof_entries]
    only_proof = [k for k in proof_entries if k not in sub_list]
    w(f"- in the submitted list but not in the proof list ({len(only_sub)}): " + (", ".join(only_sub) or "none"))
    w(f"- in the proof list but not in the submitted list ({len(only_proof)}): " + (", ".join(only_proof) or "none"))
    miss = [k for k in proof_cited if k not in proof_entries]
    w(f"- cited in the proof text but absent from the proof list ({len(miss)}): " + (", ".join(miss) or "none"))
    unc = [k for k in proof_entries if k not in proof_cited]
    w(f"- in the proof list but not cited in the proof text ({len(unc)}): " + (", ".join(unc) or "none"))
    if sub_cited:
        a = [k for k in sub_cited if k not in proof_cited]
        b = [k for k in proof_cited if k not in sub_cited]
        w(f"- cited in the submitted text but not in the proof text ({len(a)}): " + (", ".join(a) or "none"))
        w(f"- cited in the proof text but not in the submitted text ({len(b)}): " + (", ".join(b) or "none"))
    order_sub = [k for k in sub_list if k in proof_entries]
    order_proof = [k for k in proof_entries if k in sub_list]
    w("- order of the common entries: " + ("same in both lists" if order_sub == order_proof
                                          else "differs (see the entry numbers below)"))
    w("")
    n_flagged = 0
    body = []
    sub_pos = {k: i for i, k in enumerate(sub_list, 1)}
    for i, (key, pf) in enumerate(proof_entries.items(), 1):
        body.append(f"## {i}. {key}" + (f" (submitted position {sub_pos[key]})" if key in sub_pos else ""))
        body.append("")
        if key in sub_list:
            body.append(f"- Submitted, as printed: {sub_list[key]}")
        else:
            body.append("- Submitted, as printed: (not in the submitted list)")
        if key in sub_bib:
            body.append(f"- Submitted .bib fields: {fmt_fields(sub_bib[key], extras=False)}")
        if proof_kind == "fields":
            body.append(f"- Proof ({pf.get('_type', '?')}): {fmt_fields(pf)}")
            fl = flags_for(sub_list[key], sub_bib.get(key), pf) if key in sub_list else []
        else:
            body.append(f"- Proof: {pf}")
            fl = []
            if key in sub_list and norm(sub_list[key]).replace(" ", "") != norm(pf).replace(" ", ""):
                fl.append("entry text differs after removing case, punctuation and spacing")
        if fl:
            n_flagged += 1
            body.append("- Flags:")
            body += [f"  - {x}" for x in fl]
        else:
            body.append("- Flags: none")
        body.append("")
    for key in only_sub:
        body.append(f"## (submitted only) {key}")
        body.append("")
        body.append(f"- Submitted, as printed: {sub_list[key]}")
        body.append("")
    w(f"Entries with mechanical flags: {n_flagged} of {len(proof_entries)}.")
    w("")
    out += body
    Path(args.out).write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {args.out}")
    for line in out[2:12]:
        print(line)
    print(f"Entries with mechanical flags: {n_flagged} of {len(proof_entries)}.")


if __name__ == "__main__":
    main()
