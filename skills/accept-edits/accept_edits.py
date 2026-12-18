r"""Accept tracked edits in LaTeX "track changes" markup.

Edits are marked by wrapping the new text in a one-argument macro named after
the author's initials, e.g. \sh{new text} or \um{new text}, where the macro
colors its argument. "Accepting" an edit removes the wrapper (the "\sh{" and
its matching "}") and keeps the text.

The scope is a selection in one file (a line range, optionally narrowed to
the exact highlighted text). Quote calls inside the scope (\ExecuteMetaData
and the wrapper macros defined around it, such as \quotepaper, \quotereply,
\quotenotes) are followed: the edits inside the tagged region they pull are
accepted too, recursively.

Usage:
  python accept_edits.py FILE --lines A-B [--selection-file SEL.txt]
         (--macro INITIALS ... | --list) [--root ROOT.tex] [--apply] [--diff]
  python accept_edits.py FILE --tags TAG ... --macro INITIALS ... [--apply]

Without --apply nothing is written (dry run).
Exit code 0 = ran, 2 = usage problem or refused to write.
"""
import argparse
import difflib
import os
import re
import sys
from collections import defaultdict

# Declarations whose effect lasts to the end of the enclosing group. If one of
# them sits directly inside an accepted wrapper, the braces are kept so that
# the declaration does not leak into the text that follows.
DECLARATIONS = {
    'bfseries', 'itshape', 'slshape', 'scshape', 'upshape', 'mdseries', 'rmfamily', 'sffamily',
    'ttfamily', 'normalfont', 'em', 'bf', 'it', 'rm', 'sf', 'tt', 'sl', 'sc', 'tiny', 'scriptsize',
    'footnotesize', 'small', 'normalsize', 'large', 'Large', 'LARGE', 'huge', 'Huge', 'color',
    'centering', 'raggedright', 'raggedleft', 'singlespacing', 'onehalfspacing', 'doublespacing',
    'boldmath', 'unboldmath', 'selectfont', 'fontsize', 'noindent',
}


def is_letter(c):
    return ('a' <= c <= 'z') or ('A' <= c <= 'Z')


class Parsed:
    """Comment-aware scan of a tex file: brace groups, comments, control words."""

    def __init__(self, text):
        self.text = text
        self.groups = []    # dict(open_start, content_start, close, macro, parent)
        self.comments = []  # (start, end): from the % up to (not including) the newline
        self.words = []     # (start, end, name, innermost group index or None)
        self.symbols = []   # (start, end) of control symbols such as \% \{ \\
        self.unmatched_close = 0
        self._scan()

    def _scan(self):
        text = self.text
        n = len(text)
        stack = []
        i = 0
        while i < n:
            c = text[i]
            if c == '%':
                j = text.find('\n', i)
                if j < 0:
                    j = n
                if j > i and text[j - 1] == '\r':
                    j -= 1
                self.comments.append((i, j))
                i = j
                continue
            if c == '\\':
                if i + 1 < n and is_letter(text[i + 1]):
                    j = i + 1
                    while j < n and is_letter(text[j]):
                        j += 1
                    name = text[i + 1:j]
                    top = stack[-1] if stack else None
                    self.words.append((i, j, name, top))
                    k = j
                    while k < n and text[k] in ' \t':
                        k += 1
                    if k < n and text[k] == '{':
                        self.groups.append(dict(open_start=i, content_start=k + 1, close=None,
                                                macro=name, parent=top))
                        stack.append(len(self.groups) - 1)
                        i = k + 1
                    else:
                        i = j
                    continue
                self.symbols.append((i, min(i + 2, n)))
                i += 2
                continue
            if c == '{':
                self.groups.append(dict(open_start=i, content_start=i + 1, close=None, macro=None,
                                        parent=stack[-1] if stack else None))
                stack.append(len(self.groups) - 1)
            elif c == '}':
                if stack:
                    self.groups[stack.pop()]['close'] = i
                else:
                    self.unmatched_close += 1
            i += 1
        self.unclosed = len(stack)

    def in_comment(self, p):
        return any(s < p <= e for s, e in self.comments)

    def mid_token(self, p):
        return any(s < p < e for s, e, _, _ in self.words) or any(s < p < e for s, e in self.symbols)

    def innermost_group_at(self, p):
        best = None
        n = len(self.text)
        for idx, g in enumerate(self.groups):
            close = g['close'] if g['close'] is not None else n
            if g['content_start'] <= p <= close:
                if best is None or g['content_start'] > self.groups[best]['content_start']:
                    best = idx
        return best

    def is_blank(self, lo, hi):
        """True if text[lo:hi] holds only whitespace and comments."""
        i = lo
        while i < hi:
            if self.text[i] in ' \t\r\n':
                i += 1
                continue
            span = next(((s, e) for s, e in self.comments if s <= i < e), None)
            if span is None:
                return False
            i = span[1]
        return True

    def first_nonblank(self, lo, hi):
        i = lo
        while i < hi:
            if self.text[i] in ' \t\r\n':
                i += 1
                continue
            span = next(((s, e) for s, e in self.comments if s <= i < e), None)
            if span is None:
                return self.text[i]
            i = span[1]
        return ''


# ---------------------------------------------------------------- definitions

def strip_comments(text):
    out = []
    for line in text.split('\n'):
        i = 0
        buf = []
        while i < len(line):
            ch = line[i]
            if ch == '\\' and i + 1 < len(line):
                buf.append(line[i:i + 2])
                i += 2
                continue
            if ch == '%':
                break
            buf.append(ch)
            i += 1
        out.append(''.join(buf))
    return '\n'.join(out)


def balanced(text, start):
    """text[start] is '{' or '['; return (content, index after the closer)."""
    opener = text[start]
    closer = '}' if opener == '{' else ']'
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == '\\':
            i += 2
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return None, len(text)


DEF_PAT = re.compile(r'\\(?:re|provide)?newcommand\*?\s*\{?\\([A-Za-z@]+)\}?\s*|'
                     r'\\(?:re)?(?:New|Renew|Provide)DocumentCommand\s*\{?\\([A-Za-z@]+)\}?\s*')


def find_definitions(code):
    """Return {name: dict(nargs, default, body, kind)} for \\newcommand-style definitions.

    kind: 'color' (\textcolor{..}{#1} or {\color{..}#1}), 'identity' (#1), 'discard' (argument not
    used), 'other'. A later definition of the same name replaces an earlier one.
    """
    defs = {}
    for m in DEF_PAT.finditer(code):
        name = m.group(1) or m.group(2)
        i = m.end()
        nargs, default = 0, None
        if i < len(code) and code[i] == '[':
            content, i = balanced(code, i)
            if content is None or not content.strip().isdigit():
                continue
            nargs = int(content)
            j = i
            while j < len(code) and code[j] in ' \t':
                j += 1
            if j < len(code) and code[j] == '[':
                default, i = balanced(code, j)
        while i < len(code) and code[i] in ' \t\n':
            i += 1
        if i >= len(code) or code[i] != '{':
            continue
        body, _ = balanced(code, i)
        if body is None:
            continue
        b = body.strip()
        if '#1' not in b:
            kind = 'discard'
        elif b == '#1':
            kind = 'identity'
        elif re.fullmatch(r'\\textcolor\s*(\[[^\]]*\])?\s*\{[^{}]*\}\s*\{#1\}', b) or \
                re.fullmatch(r'\{?\s*\\color\s*(\[[^\]]*\])?\s*\{[^{}]*\}\s*#1\s*\}?', b):
            kind = 'color'
        else:
            kind = 'other'
        defs[name] = dict(nargs=nargs, default=default, body=body, kind=kind)
    return defs


def quote_wrappers(defs):
    """Macros defined around \\ExecuteMetaData: {name: dict(nargs, default, file_tpl, tag_tpl)}."""
    wrappers = {}
    for name, d in defs.items():
        em = re.search(r'\\ExecuteMetaData\s*', d['body'])
        if not em:
            continue
        body = d['body']
        k = em.end()
        file_tpl = None
        if k < len(body) and body[k] == '[':
            file_tpl, k = balanced(body, k)
        if k >= len(body) or body[k] != '{':
            continue
        tag_tpl, _ = balanced(body, k)
        wrappers[name] = dict(nargs=d['nargs'], default=d['default'], file_tpl=file_tpl, tag_tpl=tag_tpl)
    return wrappers


def substitute(tpl, args):
    out = tpl
    for idx, val in enumerate(args, 1):
        out = out.replace('#%d' % idx, val)
    return out


# ---------------------------------------------------------------------- files

class Doc:
    def __init__(self, path):
        self.path = path.replace('\\', '/')
        with open(path, encoding='utf-8', newline='') as f:
            self.text = f.read()
        self.parsed = Parsed(self.text)
        self.defs = find_definitions(strip_comments(self.text))
        self.spans = []  # (start, end, label, full): full = whole-span acceptance (a tagged region)


def find_region(text, tag):
    """Span of the first region %<*tag> ... %</tag>, or None."""
    a = text.find('%<*' + tag + '>')
    if a < 0:
        return None
    start = a + len('%<*' + tag + '>')
    b = text.find('%</' + tag + '>', start)
    if b < 0:
        return None
    return start, b


def calls_in_span(doc, span, wrappers, root_stem):
    """Yield (file_spec or None, tag, pos) for live quote calls whose macro starts inside span."""
    text = doc.text
    s, e = span
    for ws, we, name, _ in doc.parsed.words:
        if not (s <= ws < e):
            continue
        if name != 'ExecuteMetaData' and name not in wrappers:
            continue
        i = we
        while i < len(text) and text[i] in ' \t':
            i += 1
        if name == 'ExecuteMetaData':
            file_spec = None
            if i < len(text) and text[i] == '[':
                file_spec, i = balanced(text, i)
            if i >= len(text) or text[i] != '{':
                continue
            tag, _ = balanced(text, i)
        else:
            w = wrappers[name]
            args = []
            remaining = w['nargs']
            if w['default'] is not None:
                if i < len(text) and text[i] == '[':
                    opt, i = balanced(text, i)
                    args.append(opt)
                else:
                    args.append(w['default'])
                remaining -= 1
            ok = True
            for _ in range(remaining):
                if i < len(text) and text[i] == '{':
                    val, i = balanced(text, i)
                    args.append(val)
                else:
                    ok = False
                    break
            if not ok or any(a is None for a in args):
                continue
            file_spec = substitute(w['file_tpl'], args) if w['file_tpl'] else None
            tag = substitute(w['tag_tpl'], args)
        if tag is None or '#' in tag or (file_spec and '#' in file_spec):
            continue  # inside a macro definition
        if file_spec:
            file_spec = file_spec.replace('\\jobname', root_stem)
        yield file_spec, tag.strip(), ws


def resolve_file(file_spec, root_path):
    root_dir = os.path.dirname(root_path)
    if not file_spec:
        return root_path
    target = os.path.normpath(os.path.join(root_dir, file_spec))
    if not os.path.isfile(target) and os.path.isfile(target + '.tex'):
        target += '.tex'
    return target


def line_of(text, pos):
    return text.count('\n', 0, pos) + 1


def locate_selection(doc, lines_spec, sel_text, notes):
    """Return the (start, end) span of the selection in doc.text."""
    text = doc.text
    starts = [0]
    for m in re.finditer('\n', text):
        starts.append(m.end())
    nlines = len(starts)

    def line_span(a, b):
        a = max(1, min(a, nlines))
        b = max(a, min(b, nlines))
        end = starts[b] - 1 if b < nlines else len(text)
        if end > 0 and end <= len(text) and text[end - 1:end] == '\r':
            end -= 1
        return starts[a - 1], end

    whole = None
    if lines_spec:
        m = re.fullmatch(r'(\d+)(?:-(\d+))?', lines_spec)
        if not m:
            raise SystemExit('Bad --lines value: ' + lines_spec)
        a = int(m.group(1))
        b = int(m.group(2) or m.group(1))
        whole = line_span(a, b)
    if sel_text:
        sel = sel_text.replace('\r\n', '\n')
        if '\r\n' in text:
            sel = sel.replace('\n', '\r\n')
        for cand in (sel, sel.strip('\r\n'), sel.strip()):
            if not cand:
                continue
            if whole:
                lo = max(0, whole[0] - 2000)
                hi = min(len(text), whole[1] + 2000)
            else:
                lo, hi = 0, len(text)
            hits = [m.start() + lo for m in re.finditer(re.escape(cand), text[lo:hi])]
            if whole and len(hits) > 1:
                inside = [h for h in hits if whole[0] <= h <= whole[1]]
                if inside:
                    hits = inside[:1] if len(inside) == 1 else inside
            if len(hits) == 1:
                return hits[0], hits[0] + len(cand)
        if whole:
            notes.append('The highlighted text was not found verbatim in the given lines; '
                         'the whole lines %s are used as the selection.' % lines_spec)
        else:
            raise SystemExit('The highlighted text was not found exactly once in the file; pass --lines.')
    if not whole:
        raise SystemExit('Give --lines and/or --selection-file, or --tags.')
    return whole


# ------------------------------------------------------------------ accepting

def plan_edits(doc, targets, include_notes, report):
    """Compute edits for one file from doc.spans. Returns (inserts, repl)."""
    P = doc.parsed
    text = doc.text
    inserts = defaultdict(list)
    repl = {}
    decided = set()
    word_end = {we: name for _, we, name, _ in P.words}
    # tagged regions (full acceptance) take precedence over a partial selection
    spans = sorted(doc.spans, key=lambda sp: (not sp[3], sp[0]))
    order = sorted(range(len(P.groups)), key=lambda k: P.groups[k]['open_start'])
    for (s, e, label, full) in spans:
        for gi in order:
            g = P.groups[gi]
            if g['macro'] not in targets or g['close'] is None or gi in decided:
                continue
            o, c0, c1 = g['open_start'], g['content_start'], g['close']
            a, b = max(s, c0), min(e, c1)
            if a >= b:
                if not (s <= o and e > c1):
                    continue
                a, b = c0, c1
            where = '%s:%d' % (os.path.basename(doc.path), line_of(text, o))
            excerpt = re.sub(r'\s+', ' ', text[o:min(c1 + 1, o + 70)])
            if not include_notes and P.first_nonblank(c0, c1) == '[':
                report['skipped'].append('%s  left in place, looks like a note to coauthors: %s' % (where, excerpt))
                decided.add(gi)
                continue
            head_blank = P.is_blank(c0, a)
            tail_blank = P.is_blank(b, c1)
            bad = None
            for p, blank in ((a, head_blank), (b, tail_blank)):
                if blank:
                    continue
                if P.in_comment(p):
                    bad = 'the selection boundary is inside a comment'
                elif P.mid_token(p):
                    bad = 'the selection boundary is inside a control sequence'
                elif P.innermost_group_at(p) != gi:
                    bad = 'the selection boundary is inside a nested {...} group'
            if bad:
                report['skipped'].append('%s  left unchanged (%s): %s' % (where, bad, excerpt))
                decided.add(gi)
                continue
            leak = any(grp == gi and name in DECLARATIONS and a <= ws < b for ws, _, name, grp in P.words)
            if head_blank:
                new = '{' if leak else ''
                if not leak and o in word_end:
                    nxt = text[c0:c0 + 1]
                    if is_letter(nxt):
                        new = ' '
                    elif nxt in (' ', '\t', '\n', '\r'):
                        new = '{}'
                repl[o] = (c0 - o, new)
            else:
                inserts[a].append('}' + ('{' if leak else ''))
            if tail_blank:
                new = '}' if leak else ''
                if not leak and c1 in word_end:
                    nxt = text[c1 + 1:c1 + 2]
                    if is_letter(nxt):
                        new = ' '
                    elif nxt in (' ', '\t', '\n', '\r'):
                        new = '{}'
                repl[c1] = (1, new)
            else:
                inserts[b].append(('}' if leak else '') + '\\' + g['macro'] + '{')
            decided.add(gi)
            kind = 'whole' if (head_blank and tail_blank) else 'part'
            report['accepted'].append((doc.path, g['macro'], kind, where, label, excerpt, leak))
    return inserts, repl


def apply_edits(text, inserts, repl):
    out = []
    i = 0
    n = len(text)
    while i <= n:
        for t in inserts.get(i, ()):
            out.append(t)
        if i in repl:
            length, t = repl[i]
            out.append(t)
            i += length
            continue
        if i < n:
            out.append(text[i])
        i += 1
    new = ''.join(out)
    old_lines = text.split('\n')
    new_lines = new.split('\n')
    dropped = 0
    if len(old_lines) == len(new_lines):
        kept = []
        for ol, nl in zip(old_lines, new_lines):
            if nl.strip() == '' and ol.strip() != '':
                dropped += 1  # the line held only wrapper syntax; a blank line would be a paragraph break
                continue
            kept.append(nl)
        new = '\n'.join(kept)
    return new, dropped


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('file')
    ap.add_argument('--lines', help='A-B, 1-based inclusive line range of the selection')
    ap.add_argument('--selection-file', help='file holding the highlighted text verbatim')
    ap.add_argument('--tags', nargs='+', help='accept inside these tagged regions of FILE instead of a selection')
    ap.add_argument('--macro', action='append', default=[], help='author macro to accept, without the backslash')
    ap.add_argument('--no-variants', action='store_true', help='do not include NEW<initials>-style variants')
    ap.add_argument('--include-notes', action='store_true', help='also accept wrappers whose content starts with [')
    ap.add_argument('--root', help='root tex document (default: FILE, or its "% !TEX root" line)')
    ap.add_argument('--list', action='store_true', help='list the tracked-edit macros found in the scope')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--diff', action='store_true', help='print a unified diff')
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')

    path = os.path.normpath(os.path.abspath(a.file))
    if not os.path.isfile(path):
        print('File not found: ' + path)
        return 2
    if not a.list and not a.macro:
        print('Give at least one --macro (or use --list).')
        return 2
    docs = {}

    def get_doc(p):
        key = os.path.normcase(p)
        if key not in docs:
            docs[key] = Doc(p)
        return docs[key]

    notes = []
    doc0 = get_doc(path)
    root_path = path
    if a.root:
        root_path = os.path.normpath(os.path.abspath(a.root))
    elif '\\documentclass' not in strip_comments(doc0.text):
        m = re.search(r'^%\s*!TEX\s+root\s*=\s*(.+?)\s*$', doc0.text[:3000], re.M | re.I)
        if m:
            root_path = os.path.normpath(os.path.join(os.path.dirname(path), m.group(1)))
        else:
            notes.append('The file has no \\documentclass and no "% !TEX root" line; quote-macro and '
                         'track-change definitions are read from this file only. Pass --root if it is '
                         'input by another document.')
    if not os.path.isfile(root_path):
        print('Root document not found: ' + root_path)
        return 2
    root = get_doc(root_path)
    root_stem = os.path.splitext(os.path.basename(root_path))[0]
    wrappers = quote_wrappers(root.defs)

    # ---- scope: the selection (or tags), then the regions pulled by quote calls, recursively
    queue = []
    if a.tags:
        for tag in a.tags:
            reg = find_region(doc0.text, tag)
            if reg is None:
                print('Tag not found (or not closed) in %s: %s' % (path, tag))
                return 2
            queue.append((doc0, reg[0], reg[1], 'tag ' + tag, True))
    else:
        sel_text = None
        if a.selection_file:
            with open(a.selection_file, encoding='utf-8', newline='') as f:
                sel_text = f.read()
        s, e = locate_selection(doc0, a.lines, sel_text, notes)
        queue.append((doc0, s, e, 'selection', False))
    visited = set()
    scope_lines = []
    while queue:
        doc, s, e, label, full = queue.pop(0)
        doc.spans.append((s, e, label, full))
        scope_lines.append('%s  lines %d-%d  (%s)' % (doc.path, line_of(doc.text, s), line_of(doc.text, max(s, e - 1)), label))
        for file_spec, tag, pos in calls_in_span(doc, (s, e), wrappers, root_stem):
            target = resolve_file(file_spec, root_path)
            key = (os.path.normcase(target), tag)
            if key in visited:
                continue
            visited.add(key)
            if not os.path.isfile(target):
                notes.append('Quote call at %s:%d: target file not found: %s' % (
                    os.path.basename(doc.path), line_of(doc.text, pos), target))
                continue
            tdoc = get_doc(target)
            reg = find_region(tdoc.text, tag)
            if reg is None:
                notes.append('Quote call at %s:%d: tag "%s" not found (or not closed) in %s' % (
                    os.path.basename(doc.path), line_of(doc.text, pos), tag, target))
                continue
            queue.append((tdoc, reg[0], reg[1], 'tag ' + tag, True))

    # ---- which macros
    def merged_defs(doc):
        d = dict(root.defs)
        d.update(doc.defs)
        return d

    print('SCOPE')
    for line in scope_lines:
        print('  ' + line)

    def in_scope_counts(doc):
        counts = defaultdict(int)
        for g in doc.parsed.groups:
            if g['macro'] is None or g['close'] is None:
                continue
            if any(max(s, g['content_start']) < min(e, g['close']) or (s <= g['open_start'] and e > g['close'])
                   for s, e, _, _ in doc.spans):
                counts[g['macro']] += 1
        return counts

    if a.list:
        print('TRACKED-EDIT MACROS IN SCOPE (one-argument macros defined as a color wrapper or as plain #1)')
        any_found = False
        for doc in docs.values():
            if not doc.spans:
                continue
            defs = merged_defs(doc)
            for name, cnt in sorted(in_scope_counts(doc).items()):
                d = defs.get(name)
                if d and d['nargs'] == 1 and d['kind'] in ('color', 'identity'):
                    any_found = True
                    print('  \\%s  x%d  in %s  [%s: %s]' % (name, cnt, os.path.basename(doc.path), d['kind'], d['body'].strip()))
        if not any_found:
            print('  none')
        for nline in notes:
            print('NOTE: ' + nline)
        return 0

    report = dict(accepted=[], skipped=[])
    results = []
    refused = False
    for doc in docs.values():
        if not doc.spans:
            continue
        defs = merged_defs(doc)
        targets = set()
        for mname in a.macro:
            mname = mname.lstrip('\\')
            names = [mname]
            if not a.no_variants:
                names += [n for n in defs if n != mname and n.lower() in ('new' + mname.lower(), mname.lower() + 'new')]
            for n in names:
                d = defs.get(n)
                if d is None:
                    if n == mname:
                        targets.add(n)  # not defined in a file read here; accept by name
                    continue
                if d['nargs'] != 1 or d['kind'] == 'discard':
                    notes.append('\\%s is not accepted in %s: it is defined with %d argument(s)%s.' % (
                        n, os.path.basename(doc.path), d['nargs'],
                        ' and discards its argument, so accepting would delete text' if d['kind'] == 'discard' else ''))
                    continue
                targets.add(n)
                if n != mname and in_scope_counts(doc).get(n):
                    notes.append('\\%s is treated as a variant of \\%s in %s.' % (n, mname, os.path.basename(doc.path)))
        inserts, repl = plan_edits(doc, targets, a.include_notes, report)
        new_text, dropped = apply_edits(doc.text, inserts, repl)
        others = {n: c for n, c in in_scope_counts(doc).items()
                  if n not in targets and n in defs and defs[n]['nargs'] == 1 and defs[n]['kind'] in ('color', 'identity')}
        if new_text != doc.text:
            before, after = doc.parsed, Parsed(new_text)
            if (before.unmatched_close, before.unclosed) != (after.unmatched_close, after.unclosed):
                print('REFUSED: brace balance would change in ' + doc.path)
                refused = True
        results.append((doc, new_text, dropped, others))

    print('ACCEPTED')
    if not report['accepted']:
        print('  nothing')
    for (p, macro, kind, where, label, excerpt, leak) in report['accepted']:
        print('  %s  \\%s  %s%s  [%s]  %s' % (where, macro, kind, ' (braces kept: declaration inside)' if leak else '', label, excerpt))
    if report['skipped']:
        print('SKIPPED')
        for sline in report['skipped']:
            print('  ' + sline)
    print('OTHER TRACKED-EDIT MACROS IN SCOPE, LEFT UNTOUCHED')
    left = False
    for doc, _, _, others in results:
        for n, c in sorted(others.items()):
            left = True
            print('  \\%s  x%d  in %s' % (n, c, os.path.basename(doc.path)))
    if not left:
        print('  none')
    for nline in dict.fromkeys(notes):
        print('NOTE: ' + nline)
    for doc, new_text, dropped, _ in results:
        if dropped:
            print('NOTE: %d line(s) that held only wrapper syntax were deleted in %s.' % (dropped, os.path.basename(doc.path)))
        if a.diff and new_text != doc.text:
            for dline in difflib.unified_diff(doc.text.split('\n'), new_text.split('\n'), doc.path, doc.path + ' (after)', n=0, lineterm=''):
                print(dline if len(dline) < 500 else dline[:500] + ' [...]')
    if refused:
        return 2
    changed = [(doc, new_text) for doc, new_text, _, _ in results if new_text != doc.text]
    if a.apply:
        for doc, new_text in changed:
            with open(doc.path, 'w', encoding='utf-8', newline='') as f:
                f.write(new_text)
            print('WROTE ' + doc.path)
        if not changed:
            print('No file needed changing.')
    else:
        print('DRY RUN: %d file(s) would change%s' % (len(changed), ''.join('\n  ' + d.path for d, _ in changed)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
