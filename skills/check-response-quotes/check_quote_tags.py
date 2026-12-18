"""Check catchfilebetweentags quote calls in a LaTeX document.

catchfilebetweentags fails SILENTLY when a tag does not exist: the call
prints nothing and the log shows no error. This script finds every call
that pulls a tagged region (\\ExecuteMetaData and any wrapper macro defined
around it, e.g. \\quotepaper, \\quotenotes, \\quotereply) and verifies that
the tag exists and is well formed in the target file.

Usage:
    python check_quote_tags.py DOC.tex [--report-dir DIR]

Writes response_quotes_YYYY-MM-DD.md to DIR (default: the nearest .claude/
directory at or above DOC.tex) and prints a one-line summary.
Exit code 0 = no errors, 1 = errors found, 2 = usage problem.
"""
import argparse
import datetime
import difflib
import os
import re
import sys


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read().splitlines()


def strip_comment(line):
    """Drop an unescaped % comment (a \\% is kept)."""
    out = []
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            out.append(line[i : i + 2])
            i += 2
            continue
        if ch == "%":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def balanced(text, start):
    """text[start] is '{' or '['; return (content, index after the closer)."""
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
        i += 1
    return None, len(text)


OPEN_TAG = re.compile(r"%<\*([^>\n]+)>")
CLOSE_TAG = re.compile(r"%</([^>\n]+)>")


def collect_tags(path):
    """Return {tag: {'open': [lines], 'close': [lines]}} for a file."""
    tags = {}
    for n, line in enumerate(read_lines(path), 1):
        for m in OPEN_TAG.finditer(line):
            tags.setdefault(m.group(1), {"open": [], "close": []})["open"].append(n)
        for m in CLOSE_TAG.finditer(line):
            tags.setdefault(m.group(1), {"open": [], "close": []})["close"].append(n)
    return tags


def find_wrappers(code):
    """Find macros defined around \\ExecuteMetaData.

    Returns {name: {'nargs', 'default', 'file_tpl', 'tag_tpl'}} where the
    templates use #1..#9 for the wrapper's own arguments.
    """
    wrappers = {}
    pat = re.compile(r"\\(?:re)?newcommand\*?\s*\{?\\([A-Za-z@]+)\}?\s*")
    for m in pat.finditer(code):
        name = m.group(1)
        i = m.end()
        nargs, default = 0, None
        if i < len(code) and code[i] == "[":
            content, i = balanced(code, i)
            if content is None or not content.strip().isdigit():
                continue
            nargs = int(content)
            j = i
            while j < len(code) and code[j] in " \t":
                j += 1
            if j < len(code) and code[j] == "[":
                default, i = balanced(code, j)
        while i < len(code) and code[i] in " \t\n":
            i += 1
        if i >= len(code) or code[i] != "{":
            continue
        body, _ = balanced(code, i)
        if body is None:
            continue
        em = re.search(r"\\ExecuteMetaData\s*", body)
        if not em:
            continue
        k = em.end()
        file_tpl = None
        if k < len(body) and body[k] == "[":
            file_tpl, k = balanced(body, k)
        if k >= len(body) or body[k] != "{":
            continue
        tag_tpl, _ = balanced(body, k)
        wrappers[name] = {
            "nargs": nargs,
            "default": default,
            "file_tpl": file_tpl,
            "tag_tpl": tag_tpl,
        }
    return wrappers


def substitute(tpl, args):
    out = tpl
    for idx, val in enumerate(args, 1):
        out = out.replace(f"#{idx}", val)
    return out


def find_calls(lines, wrappers, doc_stem):
    """Yield (line_no, macro, file_spec, tag) for every live quote call."""
    names = ["ExecuteMetaData"] + sorted(wrappers, key=len, reverse=True)
    pat = re.compile(r"\\(" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-z@])")
    for n, raw in enumerate(lines, 1):
        line = strip_comment(raw)
        for m in pat.finditer(line):
            name = m.group(1)
            i = m.end()
            if name == "ExecuteMetaData":
                file_spec = None
                if i < len(line) and line[i] == "[":
                    file_spec, i = balanced(line, i)
                if i >= len(line) or line[i] != "{":
                    continue
                tag, _ = balanced(line, i)
            else:
                w = wrappers[name]
                args = []
                remaining = w["nargs"]
                if w["default"] is not None:
                    if i < len(line) and line[i] == "[":
                        opt, i = balanced(line, i)
                        args.append(opt)
                    else:
                        args.append(w["default"])
                    remaining -= 1
                ok = True
                for _ in range(remaining):
                    if i < len(line) and line[i] == "{":
                        val, i = balanced(line, i)
                        args.append(val)
                    else:
                        ok = False
                        break
                if not ok or any(a is None for a in args):
                    continue
                file_spec = substitute(w["file_tpl"], args) if w["file_tpl"] else None
                tag = substitute(w["tag_tpl"], args)
            if tag is None or "#" in tag or (file_spec and "#" in file_spec):
                continue  # inside a macro definition
            if file_spec:
                file_spec = file_spec.replace("\\jobname", doc_stem)
            yield n, name, file_spec, tag.strip()


INPUT_PAT = re.compile(r"\\(?:input|include|subfile)\s*\{([^{}#]+)\}")


def find_inputs(doc):
    """Return the tex files that the document reads with \\input or \\include,
    recursively, as long as they lie in the document's own folder tree.

    Parts of the document kept in separate files (e.g. replies/reply_1_2.tex)
    contain quote calls of their own. Files outside the folder tree (results
    tables, the paper) are not scanned. Paths are resolved relative to the
    document's folder, as TeX does.
    """
    doc_dir = os.path.dirname(doc)
    found = []
    queue = [doc]
    seen = {os.path.normcase(doc)}
    while queue:
        cur = queue.pop(0)
        for raw in read_lines(cur):
            for m in INPUT_PAT.finditer(strip_comment(raw)):
                spec = m.group(1).strip()
                if "\\" in spec:
                    continue  # built from a macro such as \jobname
                target = os.path.normpath(os.path.join(doc_dir, spec))
                if not os.path.isfile(target) and os.path.isfile(target + ".tex"):
                    target += ".tex"
                if not target.lower().endswith(".tex") or not os.path.isfile(target):
                    continue
                try:
                    inside = not os.path.relpath(target, doc_dir).startswith("..")
                except ValueError:
                    inside = False
                if not inside or os.path.normcase(target) in seen:
                    continue
                seen.add(os.path.normcase(target))
                found.append(target)
                queue.append(target)
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("--report-dir")
    a = ap.parse_args()

    doc = os.path.abspath(a.doc)
    if not os.path.isfile(doc):
        print(f"File not found: {doc}")
        return 2
    doc_dir = os.path.dirname(doc)
    doc_stem = os.path.splitext(os.path.basename(doc))[0]

    report_dir = a.report_dir
    # Project root: a subfolder can hold its own .claude (e.g., a stray
    # settings.local.json), so prefer the repository root, then a .claude that
    # looks like a project store, and only then the nearest .claude.
    candidates = []
    probe = doc_dir
    while True:
        if os.path.isdir(os.path.join(probe, ".claude")):
            candidates.append(probe)
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    project_root = None
    for c in candidates:
        if os.path.exists(os.path.join(c, ".git")):
            project_root = c
            break
    if project_root is None:
        for c in candidates:
            if any(
                os.path.exists(os.path.join(c, ".claude", x))
                for x in ("skills", "memory", "settings.json")
            ):
                project_root = c
                break
    if project_root is None and candidates:
        project_root = candidates[0]
    if report_dir is None:
        if project_root is None:
            print("No .claude directory found above the document; pass --report-dir.")
            return 2
        report_dir = os.path.join(project_root, ".claude")
    link_root = project_root or doc_dir

    def rel(path):
        return os.path.relpath(path, link_root).replace("\\", "/")

    # The document plus the files in its folder tree that it \input's: quote
    # calls in those files are compiled as part of the document.
    inputs = find_inputs(doc)
    sources = [doc] + inputs
    src_lines = {s: read_lines(s) for s in sources}
    code = "\n".join(strip_comment(l) for s in sources for l in src_lines[s])
    wrappers = find_wrappers(code)
    calls = [
        (s, n, macro, file_spec, tag)
        for s in sources
        for n, macro, file_spec, tag in find_calls(src_lines[s], wrappers, doc_stem)
    ]

    tag_cache = {}
    errors, warnings = [], []
    used = set()

    for src, n, macro, file_spec, tag in calls:
        loc = f"[{os.path.basename(src)}:{n}]({rel(src)}#L{n})"
        if not file_spec:
            errors.append((n, macro, tag, f"{loc}: call has no file argument"))
            continue
        target = os.path.normpath(os.path.join(doc_dir, file_spec))
        if not os.path.isfile(target):
            errors.append((n, macro, tag, f"{loc}: target file `{file_spec}` does not exist"))
            continue
        if target not in tag_cache:
            tag_cache[target] = collect_tags(target)
        tags = tag_cache[target]
        used.add((target, tag))
        tgt_link = f"[{os.path.basename(target)}]({rel(target)})"
        if tag not in tags or not tags[tag]["open"]:
            close = difflib.get_close_matches(tag, list(tags), n=3, cutoff=0.6)
            hint = (
                " Closest existing tag(s): " + ", ".join(f"`{c}`" for c in close) + "."
                if close
                else " No similar tag exists in that file."
            )
            errors.append(
                (n, macro, tag,
                 f"{loc}: `\\{macro}` pulls tag `{tag}`, which is not defined in {tgt_link}; "
                 f"the call prints nothing.{hint}")
            )
            continue
        info = tags[tag]
        o, c = info["open"], info["close"]
        if not c:
            errors.append(
                (n, macro, tag,
                 f"{loc}: tag `{tag}` is opened at {tgt_link} line {o[0]} but never closed.")
            )
            continue
        if c[0] < o[0]:
            errors.append(
                (n, macro, tag,
                 f"{loc}: tag `{tag}` closes (line {c[0]}) before it opens (line {o[0]}) in {tgt_link}.")
            )
            continue
        if len(o) > 1 or len(c) > 1:
            warnings.append(
                f"{loc}: tag `{tag}` is defined more than once in {tgt_link} "
                f"(opens at lines {o}, closes at lines {c}); only the first region is used."
            )
        tlines = read_lines(target)
        region = [strip_comment(x).strip() for x in tlines[o[0] : c[0] - 1]]
        if not any(region):
            warnings.append(
                f"{loc}: the region tagged `{tag}` in {tgt_link} (lines {o[0]}-{c[0]}) "
                f"contains no text."
            )
        if target == src and o[0] < n < c[0]:
            errors.append(
                (n, macro, tag,
                 f"{loc}: the call to tag `{tag}` sits inside its own tagged region "
                 f"(lines {o[0]}-{c[0]}), which recurses without end.")
            )

    # Tags defined in the document itself but never pulled from it.
    orphans = []
    own_tags = collect_tags(doc)
    for tag, info in sorted(own_tags.items()):
        if (doc, tag) not in used and info["open"]:
            orphans.append((tag, info["open"][0]))

    today = datetime.date.today().isoformat()
    out_path = os.path.join(report_dir, f"response_quotes_{today}.md")
    r = []
    r.append(f"# Quote-tag audit: {os.path.basename(doc)} ({today})\n")
    wr = ", ".join(f"`\\{w}`" for w in sorted(wrappers)) or "none"
    r.append(
        f"Summary: {len(errors)} error(s) and {len(warnings)} warning(s) across "
        f"{len(calls)} quote call(s) to {len(tag_cache)} target file(s). "
        + (
            f"Calls were read from the document and from {len(inputs)} file(s) it inputs: "
            + ", ".join(f"[{os.path.basename(p)}]({rel(p)})" for p in inputs)
            + ". "
            if inputs
            else ""
        )
        +
        f"Wrapper macros detected around `\\ExecuteMetaData`: {wr}. "
        f"Correct calls are not listed.\n"
    )
    r.append("## Errors (the call prints nothing or breaks)\n")
    if errors:
        for i, (_, _, _, msg) in enumerate(errors, 1):
            r.append(f"{i}. {msg}")
    else:
        r.append("None.")
    r.append("\n## Warnings\n")
    if warnings:
        for i, msg in enumerate(warnings, 1):
            r.append(f"{i}. {msg}")
    else:
        r.append("None.")
    if orphans:
        r.append("\n## Tags defined in this document but never pulled from it\n")
        r.append(
            "These are harmless; they may be leftovers, or the original of a passage "
            "whose copy was deleted.\n"
        )
        for i, (tag, ln) in enumerate(orphans, 1):
            r.append(f"{i}. `{tag}` at [{os.path.basename(doc)}:{ln}]({rel(doc)}#L{ln})")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(r) + "\n")

    print(
        f"{len(errors)} error(s), {len(warnings)} warning(s), {len(calls)} call(s) checked. "
        f"Report: {out_path}"
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
