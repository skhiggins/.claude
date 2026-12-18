"""Check a compiled anonymous PDF for information that identifies the authors.

Usage:
  python anon_check_pdf.py ANON.pdf --terms-file terms.json [--term TEXT ...]
                           [--named NAMED.pdf] [--title-page TITLE.pdf]
                           [--final-name NAME.pdf] [--render-dir DIR]

terms.json is written by anon_scan_source.py --write-terms (author names, affiliations,
emails, identifiers). The script needs PyMuPDF (pip install pymupdf). Sections printed:

  FILENAME   whether the PDF's file name (or --final-name, the name it will be uploaded
             under) contains an author's name
  METADATA   the document properties and the XMP packet
  FIRSTPAGE  the text of page 1 (the title and abstract should be there, without authors)
  TEXT       matches of the terms and of generic patterns in the text, with page numbers
  LINKS      link targets (URIs) in the PDF: flagged ones, then a count per domain
  RAW        author names, emails, and the operating-system user name in the file's raw
             bytes and in its inflated streams (figure metadata, attachments, and so on)
  STRUCTURE  page count and the pages on which the references and appendices start
  DIFF       with --named: words that only one of the two versions contains
  TITLEPAGE  with --title-page: whether it contains the author names and the abstract
  RENDER     with --render-dir: PNG images of page 1 of each PDF, to be viewed
  SUMMARY    number of FLAG lines

Lines that start with FLAG need a decision. Lines that start with REVIEW need a look:
most are harmless (for example an affiliation term that matches a publisher in the
reference list).
"""

import argparse
import getpass
import re
import sys
from collections import Counter, OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from anon_common import compiled_generic, load_terms, term_regex  # noqa: E402

try:
    import fitz  # PyMuPDF
except ImportError:
    sys.exit("ERROR: PyMuPDF is required (pip install pymupdf)")

FLAGS = 0


def flag(section, msg):
    global FLAGS
    FLAGS += 1
    print(f"FLAG\t{section}\t{msg}")


def page_texts(doc):
    out = []
    for page in doc:
        t = page.get_text()
        t = re.sub(r"(\w)-\n\s*(\w)", r"\1\2", t)      # rejoin words hyphenated at line ends
        out.append(t)
    return out


def ctx(text, s, e, width=60):
    return re.sub(r"\s+", " ", text[max(0, s - width):min(len(text), e + width)]).strip()


def words(text):
    text = re.sub(r"(\w)-\n\s*(\w)", r"\1\2", text)
    w = re.findall(r"[^\W\d_][\w'’\-]*|\d[\d,.\-]*", text)
    return Counter(x for x in w if not re.fullmatch(r"\d{1,3}", x))   # drop footnote and page numbers


def variants(term):
    """Byte encodings under which a string can sit in a PDF outside the page text."""
    out = set()
    for t in {term, term.lower(), term.upper(), term.title()}:
        for enc in ("utf-8", "latin-1", "utf-16-be", "utf-16-le"):
            try:
                b = t.encode(enc)
            except UnicodeEncodeError:
                continue
            out.add(b)
            out.add(b.hex().encode())
            out.add(b.hex().upper().encode())
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--terms-file")
    ap.add_argument("--term", action="append", default=[])
    ap.add_argument("--named")
    ap.add_argument("--title-page")
    ap.add_argument("--final-name", help="file name the anonymous PDF will be uploaded under")
    ap.add_argument("--render-dir")
    ap.add_argument("--max-per-term", type=int, default=8)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    pdf = Path(args.pdf).resolve()
    if not pdf.exists():
        sys.exit(f"ERROR: {pdf} not found")
    terms = load_terms(args.terms_file) if args.terms_file else {}
    terms.setdefault("extra", [])
    terms["extra"] += args.term
    names = terms.get("names", [])
    surnames = [n for n in names if " " not in n]
    if not names and not args.term:
        print("WARNING\tno author names were given; run anon_scan_source.py --write-terms first or pass --term")

    doc = fitz.open(str(pdf))
    pages = page_texts(doc)
    full = "\n\f".join(pages)

    # ---------------- FILENAME ----------------
    for label, fname in (("built file", pdf.name), ("upload name", args.final_name)):
        if not fname:
            continue
        hits = [s for s in surnames + terms["extra"] if re.search(re.escape(s), fname, re.I)]
        if hits:
            flag("FILENAME", f"{label} '{fname}' contains {', '.join(hits)}; give the anonymous PDF a neutral name")
        else:
            print(f"FILENAME\tok\t{label} '{fname}' does not contain an author's name")

    # ---------------- METADATA ----------------
    meta = doc.metadata or {}
    all_terms = []
    for key in ("names", "affiliations", "emails", "identifiers", "extra"):
        for t in terms.get(key, []):
            all_terms.append((key, t, term_regex(t)))
    for k in ("title", "author", "subject", "keywords", "creator", "producer"):
        v = (meta.get(k) or "").strip()
        print(f"METADATA\t{k}\t{v if v else '(empty)'}")
        if k == "author" and v:
            flag("METADATA", f"the Author property is '{v}'")
        elif v and any(rx.search(v) for _, _, rx in all_terms):
            flag("METADATA", f"the {k} property contains a search term: '{v}'")
    try:
        xmp = doc.get_xml_metadata() or ""
    except Exception:
        xmp = ""
    print(f"METADATA\txmp\t{'present, ' + str(len(xmp)) + ' characters' if xmp else '(none)'}")
    for key, t, rx in all_terms:
        if xmp and rx.search(xmp):
            flag("METADATA", f"the XMP packet contains '{t}'")

    # ---------------- FIRSTPAGE ----------------
    print("FIRSTPAGE\t--- text of page 1 ---")
    for line in [l for l in pages[0].splitlines() if l.strip()][:40] if pages else []:
        print(f"FIRSTPAGE\t{line.strip()[:160]}")

    # ---------------- STRUCTURE ----------------
    print(f"STRUCTURE\tpages\t{doc.page_count}")
    seen_heads = set()
    for i, t in enumerate(pages, 1):
        for line in t.splitlines():
            s = line.strip()
            m = re.fullmatch(r"(?:\d+\s+|[A-Z]\s+)?(References|Bibliography|(?:Supplement(?:al|ary)|Online|Internet|Web)\s+(?:Appendix|Appendices|Material|Materials)|Appendix(?:\s+[A-Z])?|Appendices)", s)
            if m and m.group(1) not in seen_heads:
                seen_heads.add(m.group(1))
                print(f"STRUCTURE\theading\t'{s}' on PDF page {i}")

    # ---------------- TEXT ----------------
    ref_start = None
    for i, t in enumerate(pages, 1):
        if re.search(r"^\s*(?:\d+\s+)?(References|Bibliography)\s*$", t, re.M):
            ref_start = i
            break
    by_term = OrderedDict()
    for key, t, rx in all_terms:
        for i, text in enumerate(pages, 1):
            for m in rx.finditer(text):
                by_term.setdefault((key, t), []).append((i, ctx(text, m.start(), m.end())))
    hard = {"names", "emails", "identifiers", "extra"}
    for (key, t), hits in by_term.items():
        pgs = sorted({p for p, _ in hits})
        where = f"{len(hits)} match(es) on PDF page(s) {', '.join(map(str, pgs[:25]))}{' ...' if len(pgs) > 25 else ''}"
        if key in hard:
            flag("TEXT", f"{key} term '{t}': {where}")
        else:
            print(f"REVIEW\tTEXT\t{key} term '{t}': {where}")
        for p, c in hits[:args.max_per_term]:
            note = " (in or after the reference list)" if ref_start and p >= ref_start else ""
            print(f"\t\tp.{p}{note}: {c}")
    if not by_term:
        print("TEXT\tok\tnone of the author-specific terms occurs in the text")
    gen_hits = OrderedDict()
    for cat, rx in compiled_generic():
        for i, text in enumerate(pages, 1):
            for m in rx.finditer(text):
                gen_hits.setdefault((cat, m.group(0).lower()), []).append((i, ctx(text, m.start(), m.end())))
    for (cat, what), hits in gen_hits.items():
        pgs = sorted({p for p, _ in hits})
        print(f"REVIEW\tTEXT\tgeneric {cat} pattern '{what}': {len(hits)} match(es) on PDF page(s) {', '.join(map(str, pgs[:25]))}")
        for p, c in hits[:args.max_per_term]:
            print(f"\t\tp.{p}: {c}")

    # ---------------- LINKS ----------------
    uris = OrderedDict()
    for i, page in enumerate(doc, 1):
        for link in page.get_links():
            u = link.get("uri")
            if u:
                uris.setdefault(u, []).append(i)
    generic = compiled_generic()
    domains = Counter()
    for u, pgs in uris.items():
        dom = re.sub(r"^[a-z]+:(//)?(www\.)?", "", u, flags=re.I).split("/")[0].lower()
        domains[dom] += 1
        term_hits = [t for _, t, rx in all_terms if rx.search(u)]
        gen = sorted({cat for cat, rx in generic if rx.search(u)})
        if term_hits or u.lower().startswith("mailto:"):
            flag("LINKS", f"{u} (PDF page {pgs[0]}) matches {', '.join(term_hits) or 'an email link'}")
        elif gen:
            print(f"REVIEW\tLINKS\t{u} (PDF page {pgs[0]}): {', '.join(gen)}")
    print(f"LINKS\tdistinct external links: {len(uris)}\t" + ", ".join(f"{d} ({n})" for d, n in domains.most_common()))

    # ---------------- RAW ----------------
    raw_terms = OrderedDict()
    for t in names + terms.get("emails", []) + terms.get("extra", []):
        raw_terms[t] = variants(t)
    user = getpass.getuser()
    if user and len(user) >= 4:
        raw_terms[f"{user} (operating-system user name)"] = variants(user)
    data = pdf.read_bytes()
    raw_found = OrderedDict()
    for t, vs in raw_terms.items():
        if any(v in data for v in vs):
            raw_found.setdefault(t, []).append("the file's raw bytes")
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref, compressed=True).encode("latin-1", errors="replace")
            stream = doc.xref_stream(xref) if doc.xref_is_stream(xref) else b""
        except Exception:
            continue
        blob = obj + b"\n" + (stream or b"")
        for t, vs in raw_terms.items():
            if any(v in blob for v in vs):
                kind = re.search(rb"/(?:Sub)?[Tt]ype\s*/(\w+)", obj)
                raw_found.setdefault(t, []).append(f"object {xref}" + (f" ({kind.group(1).decode()})" if kind else ""))
    if raw_found:
        for t, places in raw_found.items():
            flag("RAW", f"'{t}' occurs in {', '.join(places[:10])}{' ...' if len(places) > 10 else ''}")
    else:
        print(f"RAW\tok\tnone of {len(raw_terms)} strings (names, emails, user name) occurs in the raw bytes or inflated streams")
    try:
        n_emb = doc.embfile_count()
    except Exception:
        n_emb = 0
    if n_emb:
        flag("RAW", f"the PDF has {n_emb} embedded file(s): {', '.join(doc.embfile_names())}")

    # ---------------- DIFF ----------------
    if args.named:
        named = fitz.open(args.named)
        ntext = "\n".join(page_texts(named))
        a, b = words(ntext), words(full)
        only_named, only_anon = a - b, b - a
        fmt = lambda c: " ".join(f"{k}x{v}" if v > 1 else k for k, v in sorted(c.items()))  # noqa: E731
        print(f"DIFF\tpages\tnamed {named.page_count}, anonymous {doc.page_count}")
        print(f"DIFF\tonly in the named version ({sum(only_named.values())} words)\t{fmt(only_named)[:6000]}")
        print(f"DIFF\tonly in the anonymous version ({sum(only_anon.values())} words)\t{fmt(only_anon)[:6000]}")
        named.close()

    # ---------------- TITLEPAGE ----------------
    if args.title_page:
        tp = fitz.open(args.title_page)
        tt = "\n".join(page_texts(tp))
        print(f"TITLEPAGE\tpages\t{tp.page_count}")
        full_names = [n for n in names if " " in n] or names
        missing = [n for n in full_names if not term_regex(n).search(tt)]
        if missing:
            flag("TITLEPAGE", f"author name(s) not found on the title page: {', '.join(missing)}")
        else:
            print(f"TITLEPAGE\tok\tall {len(full_names)} author name(s) are on the title page")
        has_abs = bool(re.search(r"^\s*Abstract\s*$", tt, re.M | re.I))
        print(f"TITLEPAGE\t{'ok' if has_abs else 'note'}\t{'has' if has_abs else 'does not have'} an 'Abstract' heading")
        if re.search(r"[a-z]\.[A-Z][a-z]", tt):
            print("REVIEW\tTITLEPAGE\ta period is followed directly by a capital letter (possible lost space between sentences): "
                  + ", ".join(sorted(set(re.findall(r"\w+\.[A-Z][a-z]+", tt)))[:8]))
        tp.close()

    # ---------------- RENDER ----------------
    if args.render_dir:
        rdir = Path(args.render_dir)
        rdir.mkdir(parents=True, exist_ok=True)
        jobs = [("anon_page1.png", pdf)] + ([("title_page1.png", Path(args.title_page))] if args.title_page else [])
        for name, p in jobs:
            d = fitz.open(str(p))
            d[0].get_pixmap(dpi=70).save(str(rdir / name))
            d.close()
            print(f"RENDER\t{(rdir / name).as_posix()}")

    print(f"SUMMARY\tflags={FLAGS}")
    doc.close()


if __name__ == "__main__":
    main()
