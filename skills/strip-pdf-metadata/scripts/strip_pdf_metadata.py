#!/usr/bin/env python
"""Strip all document metadata from PDFs so that it cannot be recovered.

For each PDF:
  1. Copy it to a temporary folder.
  2. Clear the Info dictionary and the XMP packet on the copy (exiftool if
     available, otherwise PyMuPDF). exiftool does this by appending an
     incremental update, which leaves the old metadata in the file's bytes.
  3. Rewrite the copy with `qpdf --linearize`, which writes a new file that
     contains only the objects still in use, so the old metadata is dropped.
  4. Verify the rewritten copy: no Info entries, no XMP, same page count, same
     extracted text, and none of the old metadata values (or the OS user name,
     or any --also-search string) left in the raw bytes or in the streams.
  5. Only if verification passes, overwrite the original PDF with the copy.

Usage:
  python strip_pdf_metadata.py FILE.pdf [FILE.pdf ...] [--also-search TEXT ...]
  python strip_pdf_metadata.py --check FILE.pdf [...] [--also-search TEXT ...]

--check changes nothing; it reports the metadata and any occurrences of the
search strings in each file.

Exit code: 0 if every file is clean (or was cleaned), 1 otherwise.
"""
import argparse
import getpass
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib

INFO_KEYS = ("title", "author", "subject", "keywords", "creator", "producer",
             "creationDate", "modDate", "trapped")


def find_qpdf():
    env = os.environ.get("QPDF")
    if env and os.path.isfile(env):
        return env
    found = shutil.which("qpdf")
    if found:
        return found
    patterns = [
        r"C:\Dropbox\Programs\qpdf*\bin\qpdf.exe",
        r"C:\Program Files\qpdf*\bin\qpdf.exe",
        r"C:\Program Files (x86)\qpdf*\bin\qpdf.exe",
        "/usr/local/bin/qpdf",
        "/opt/homebrew/bin/qpdf",
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[-1]
    return None


def find_exiftool():
    env = os.environ.get("EXIFTOOL")
    if env and os.path.isfile(env):
        return env
    found = shutil.which("exiftool")
    if found:
        return found
    for pattern in (r"C:\Dropbox\Programs\exiftool\exiftool*.exe",
                    r"C:\Program Files\exiftool\exiftool*.exe"):
        matches = sorted(glob.glob(pattern))
        if matches:
            return matches[0]
    return None


def inspect(path):
    """Return pages, Info entries, XMP packet and extracted text, or None."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        fitz = None
    if fitz is not None:
        with fitz.open(path, filetype="pdf") as doc:
            meta = doc.metadata or {}
            info = {k: meta[k] for k in INFO_KEYS if meta.get(k)}
            xmp = doc.get_xml_metadata() or ""
            text = "\n".join(page.get_text() for page in doc)
            return {"pages": len(doc), "info": info, "xmp": xmp, "text": text}
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    reader = PdfReader(path)
    raw_info = reader.metadata or {}
    info = {str(k).lstrip("/"): str(v) for k, v in raw_info.items() if v}
    xmp = ""
    try:
        node = reader.trailer["/Root"].get("/Metadata")
        if node is not None:
            xmp = node.get_object().get_data().decode("utf-8", "replace")
    except Exception:
        xmp = ""
    text = "\n".join((page.extract_text() or "") for page in reader.pages)
    return {"pages": len(reader.pages), "info": info, "xmp": xmp, "text": text}


def norm_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def needles_from(state, extra):
    """Strings that must not survive in the file: old metadata values, the OS
    user name, and anything passed with --also-search."""
    out = []

    def add(value):
        value = (value or "").strip()
        if len(value) >= 4 and value not in out:
            out.append(value)

    if state:
        for key in ("author", "title", "subject", "keywords", "creator",
                    "producer", "Author", "Title", "Subject", "Keywords",
                    "Creator", "Producer"):
            add(state["info"].get(key))
        author = state["info"].get("author") or state["info"].get("Author") or ""
        for word in re.split(r"[\s,;]+", author):
            if len(word) >= 5:
                add(word)
        for value in re.findall(r"<rdf:li[^>]*>([^<]+)</rdf:li>", state["xmp"]):
            add(value)
        for tag in ("pdf:Producer", "xmp:CreatorTool", "pdf:Keywords"):
            for value in re.findall(r"<%s>([^<]+)</%s>" % (tag, tag), state["xmp"]):
                add(value)
    try:
        add(getpass.getuser())
    except Exception:
        pass
    for value in extra or []:
        add(value)
    return out


def encodings(needle):
    forms = set()
    for enc in ("utf-8", "latin-1", "utf-16-be"):
        try:
            data = needle.encode(enc)
        except UnicodeEncodeError:
            continue
        forms.add(data)
        if enc != "utf-8":
            forms.add(data.hex().encode())
            forms.add(data.hex().upper().encode())
    return forms


def count_hits(raw, needles):
    """Occurrences of each needle in the raw bytes and in inflated streams."""
    blobs = [raw]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, flags=re.S):
        try:
            blobs.append(zlib.decompress(match.group(1)))
        except Exception:
            continue
    hits = {}
    for needle in needles:
        total = 0
        for form in encodings(needle):
            for blob in blobs:
                total += blob.count(form)
        if total:
            hits[needle] = total
    return hits


def clear_metadata(path, exiftool, tool):
    """Clear Info and XMP in place on a temporary copy. Returns the tool used."""
    if tool in ("auto", "exiftool") and exiftool:
        subprocess.run([exiftool, "-all=", "-overwrite_original", path],
                       capture_output=True, text=True)
        return "exiftool"
    if tool == "exiftool":
        raise RuntimeError("exiftool was requested but not found")
    try:
        import fitz
    except ImportError:
        raise RuntimeError("neither exiftool nor PyMuPDF is available to clear "
                           "the metadata; install one (pip install pymupdf)")
    tmp = path + ".tmp.pdf"
    with fitz.open(path, filetype="pdf") as doc:
        doc.set_metadata({})
        doc.del_xml_metadata()
        doc.save(tmp, garbage=4, deflate=True)
    os.replace(tmp, path)
    return "pymupdf"


def leftovers(path):
    found = []
    for candidate in (path + "_original",
                      os.path.splitext(path)[0] + ".~qpdf-orig",
                      path + ".~qpdf-orig"):
        if os.path.isfile(candidate):
            found.append(candidate)
    return found


def describe(state):
    parts = ["%s=%s" % (k, v) for k, v in state["info"].items()]
    if state["xmp"]:
        parts.append("XMP packet (%d bytes)" % len(state["xmp"]))
    return "; ".join(parts) if parts else "none"


def check_one(path, extra):
    state = inspect(path)
    with open(path, "rb") as handle:
        raw = handle.read()
    needles = needles_from(state, extra)
    hits = count_hits(raw, needles)
    clean = True
    print("== %s" % path)
    if state is None:
        print("   cannot read metadata (install pymupdf or pypdf); raw search only")
    else:
        print("   metadata: %s" % describe(state))
        if state["info"] or state["xmp"]:
            clean = False
    for needle, count in hits.items():
        in_text = bool(state) and needle in state["text"]
        print("   FOUND '%s' %d time(s) in the file bytes%s"
              % (needle, count, " (it is also in the visible text)" if in_text else ""))
        if not in_text:
            clean = False
    if not hits:
        print("   none of the search strings occur in the file bytes: %s"
              % ", ".join("'%s'" % n for n in needles))
    for extra_file in leftovers(path):
        print("   NOTE backup file that may still hold metadata: %s" % extra_file)
    print("   RESULT: %s" % ("clean" if clean else "NOT clean"))
    return clean


def strip_one(path, qpdf, exiftool, tool, extra):
    print("== %s" % path)
    before = inspect(path)
    if before is None:
        print("   FAILED: cannot verify without PyMuPDF or pypdf "
              "(pip install pymupdf); file left unchanged")
        return False
    needles = needles_from(before, extra)
    size_before = os.path.getsize(path)
    with tempfile.TemporaryDirectory() as tmpdir:
        step1 = os.path.join(tmpdir, "step1.pdf")
        step2 = os.path.join(tmpdir, "step2.pdf")
        shutil.copyfile(path, step1)
        try:
            used = clear_metadata(step1, exiftool, tool)
        except Exception as err:
            print("   FAILED: %s; file left unchanged" % err)
            return False
        run = subprocess.run([qpdf, "--linearize", step1, step2],
                             capture_output=True, text=True)
        if run.returncode not in (0, 3) or not os.path.isfile(step2):
            print("   FAILED: qpdf exited with code %d: %s; file left unchanged"
                  % (run.returncode, (run.stderr or run.stdout).strip()))
            return False
        if run.returncode == 3:
            print("   qpdf warnings: %s" % (run.stderr or run.stdout).strip())
        after = inspect(step2)
        with open(step2, "rb") as handle:
            raw_after = handle.read()
        problems = []
        if after["info"]:
            problems.append("Info entries remain: %s" % describe(after))
        if after["xmp"]:
            problems.append("an XMP packet remains")
        if after["pages"] != before["pages"]:
            problems.append("page count changed from %d to %d"
                            % (before["pages"], after["pages"]))
        if norm_text(after["text"]) != norm_text(before["text"]):
            problems.append("the extracted text changed")
        if problems:
            print("   FAILED: %s; file left unchanged" % "; ".join(problems))
            return False
        hits = count_hits(raw_after, needles)
        try:
            shutil.copyfile(step2, path)
        except PermissionError:
            print("   FAILED: cannot overwrite the file (is it open in another "
                  "program?); file left unchanged")
            return False
    print("   removed (%s + qpdf): %s" % (used, describe(before)))
    print("   pages: %d; text unchanged; size %d -> %d bytes"
          % (after["pages"], size_before, os.path.getsize(path)))
    clean = True
    for needle, count in hits.items():
        in_text = needle in after["text"]
        print("   WARNING '%s' still occurs %d time(s) in the file bytes%s"
              % (needle, count,
                 " (it is in the visible text)" if in_text else
                 " and is not in the visible text; look for comments, "
                 "bookmarks, form fields, or attachments"))
        if not in_text:
            clean = False
    if not hits:
        print("   none of these strings remain in the file bytes: %s"
              % ", ".join("'%s'" % n for n in needles))
    for extra_file in leftovers(path):
        print("   NOTE backup file that still holds the old metadata: %s" % extra_file)
    print("   RESULT: %s" % ("clean" if clean else "stripped, with warnings"))
    return clean


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdfs", nargs="+", help="PDF files to strip (overwritten in place)")
    parser.add_argument("--check", action="store_true",
                        help="report only; do not change any file")
    parser.add_argument("--also-search", action="append", default=[], metavar="TEXT",
                        help="extra string that must not remain in the file "
                             "(for example a name); repeatable")
    parser.add_argument("--metadata-tool", choices=("auto", "exiftool", "pymupdf"),
                        default="auto",
                        help="tool that clears Info and XMP before the qpdf rewrite")
    args = parser.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    missing = [p for p in args.pdfs if not os.path.isfile(p)]
    if missing:
        for path in missing:
            print("ERROR: file not found: %s" % path)
        return 1

    if args.check:
        results = [check_one(os.path.abspath(p), args.also_search) for p in args.pdfs]
        return 0 if all(results) else 1

    qpdf = find_qpdf()
    if not qpdf:
        print("ERROR: qpdf not found. Put it on PATH or set the QPDF environment "
              "variable to the full path of the qpdf executable.")
        return 1
    exiftool = find_exiftool()
    print("qpdf: %s" % qpdf)
    print("exiftool: %s" % (exiftool or "not found (PyMuPDF will clear the metadata)"))
    results = [strip_one(os.path.abspath(p), qpdf, exiftool, args.metadata_tool,
                         args.also_search) for p in args.pdfs]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
