---
name: make-exhibit-onepage
description: Shrink an exhibit (table or figure) until the exhibit and its full note fit together on one PDF page, by iteratively reducing its adjustbox/includegraphics width and recompiling. Takes a label, caption, or the IDE selection as the target; with no target, checks and fixes every exhibit in the paper (the main tex file plus all tex files it \inputs recursively). Use when the user calls /make-exhibit-onepage or asks to downsize or resize an exhibit so its note fits on the same page as the exhibit.
---

# Make an exhibit fit on one page with its note

A table or figure can be taller than the space its note needs, so the note spills onto the next page. Two fixes, in this order:

1. **If the exhibit does not start at the top of its page** (prose above it shares the page), add a `\clearpage` before the exhibit block (before its `\singlespacing` line if it has one) so it starts on its own page, and re-check. Do not shrink an exhibit to fit beside preceding prose (ruled by the user 2026-12-17).
2. **If it still spills on a page of its own**, scale the exhibit down — reduce the `max width` of the `\adjustbox` wrapping the table, or the `width` of the `\includegraphics` — until the float and its complete note render on the same PDF page. Scaling the width scales the height proportionally, so a width reduction frees vertical space.

To tell whether the exhibit starts its own page, check whether any body text precedes the caption on the caption's PDF page (ignore the running header and page number).

## Target and scope

- **Target exhibit**: the label or caption named in the argument, or the exhibit containing the IDE selection. **No target → all-exhibits mode**: process every `\begin{table}`/`\begin{figure}` in the paper.
- **Root tex file**: the file open in the IDE if it has `\documentclass`; if the open file is an `\input` fragment, find the root by searching the project's tex files for an uncommented `\input` of it. In iZettle_fee the root is `paper/BehavioralFirmsProfitableOpportunities.tex`.
- **Paper = root + every uncommented `\input{...}.tex`, recursively.** Exhibits usually live in dedicated appendix files.
- **Never edit the auto-generated files in `results/`** (`results/tables/`, `results/figures/`, `results/numbers/`) — the width knob is always in the paper-side wrapper around the `\input`/`\includegraphics`.
- **Only shrink, never grow.** An exhibit that already fits is left untouched (report it as fine). Honor any deliberate-width notes in project memory.
- **[iZettle_fee]** Fix widths on the paper side only. The response doc's copies keep their own `max width=1\textwidth` convention and their own pagination; do not tune them unless the user asks.

## Compile strategy

- Compile in the root file's directory with `pdflatex -synctex=1 -interaction=nonstopmode <root>.tex`.
- If `<root>.aux` and `<root>.bbl` already exist, **iterate with single pdflatex passes** — the bibliography stays warm and pagination is accurate. If they do not exist, run the full sequence once first.
- After the last width change, run the **full sequence** per the document's backend (biblatex/biber: `pdflatex → biber → pdflatex`; classic bibtex: `pdflatex → bibtex → pdflatex → pdflatex`) so the delivered PDF is clean.

## Detecting whether a note spills (the fiddly part)

Work from the **rendered PDF text**, not the tex, using `pdftotext`. For the target exhibit, derive plain-text search strings as pdftotext will render them:

- the **caption title** (the text inside `\caption{...}`, without any `Table~X:` prefix);
- a **distinctive phrase from the last sentence of the note** before the significance line (e.g. "prior to taking logs");
- the **note's final line**, usually the stars line, rendered as `* p < 0.1, ** p < 0.05, *** p < 0.01.` (sometimes followed by a Romano-Wolf plus-signs sentence — then that is the final line).

Rules for choosing phrases: strip macros and math (`$p$-value` renders as `p-value`, `\makequote{X}` as `"X`, `~` as a space); avoid `\inputnumber` output, numbers that scripts may change, and long words that pdftotext may merge across a line-break hyphen (e.g. "Heteroskedasticity-robust" can render as "Heteroskedasticityrobust"); 3–8 words is right.

Find each string's page with the helper script in this skill's directory:

```
bash <skill-dir>/find_pages.sh <root>.pdf "prior to taking logs"
```

The stars line and similar phrases appear in **many** notes, so never trust a global match: first find the caption's page N (the caption title is usually unique), then extract that page alone (`pdftotext -q -f N -l N <root>.pdf -`) and check the note-end strings occur **on page N**. The exhibit fits iff caption, note-start, and note-end are all on the same page. Checking the top of page N+1 confirms what spilled.

## MANDATORY: verify on the rendered page before reporting "fits"

The pdftotext page checks above are a **screening heuristic only**, and they have a blind spot that has produced false "fits" verdicts: an unbreakable float or `[H]` block that overruns the page bottom triggers **no log warning** (no `Overfull \vbox`, no `Float too large` in some configurations), and pdftotext assigns the off-page overflow text **to the same page**, so "note-end on the caption's page" passes while the table visibly spills past the margin or through the page number.

Therefore, before telling the user an exhibit fits — always, no exceptions — verify on the **rendered page**:

1. **Render and look** (authoritative): `pdftoppm -f N -l N -r 60 -png <root>.pdf <out>` and open the PNG with the Read tool. Check with your own eyes: the full note is present, nothing crosses into the bottom margin beyond what was agreed, and nothing touches the page number. This is the only check that catches content overlapping the folio.
2. **Ink bounding box** (fast geometric cross-check): `gswin64c -q -o nul -sDEVICE=bbox -dFirstPage=N -dLastPage=N <root>.pdf` prints `%%BoundingBox: llx lly urx ury`. On normal pages the folio sets the ink floor, so lly is constant across pages; an lly on the exhibit's page below its neighbors' means ink extends past the page number — definite overflow. (Equal lly does **not** prove no overlap with the folio; that is why step 1 is required.)

Use the text checks to drive the bisection iterations (they are cheap), then run both rendered-page checks on the **final** width. A fit claim made to the user without step 1 is a protocol violation. Rendering the page also catches problems the exhibit-local checks miss entirely, e.g. a *previous* exhibit's note tail spilling onto this page, or the table's bottomrule printing over the note's first line (a too-aggressive `\vspace{-\baselineskip}` pull-up).

**Duplicate-copy trap**: in the iZettle_fee response doc an exhibit can legitimately appear once per referee/editor section (show-once is per referee), so the same caption matches several pages. `find_pages.sh` lists all of them — verify the page belonging to **the copy whose width you edited** (match via the source file you changed and its position in the document), not the first match. On 2026-12-18 several rounds of edits to the Reply 1.2 copy (p65) were "verified" against the editor reply's copy (p32) this way.

**Response-doc exhibits: own page first, then fill it.** The response doc has no page budget, so when a response-doc exhibit's note spills, the first move is to isolate the exhibit on its own page with a `\clearpage` before it (and check what follows it), matching the document's existing separator pattern — shrink the width only if the exhibit still spills when it has the whole page to itself. And when a cap below the convention width is needed (user ruling 2026-12-18): **make the exhibit as large as possible so that exhibit + note fill the whole page** — bisect to the largest 0.01-grid width whose rendered page shows the complete note, and confirm on the rendered image that the leftover gap is less than one step's worth (~6pt), not several lines.

## Fix loop for one exhibit

1. Locate the width knob: `\adjustbox{max width=X\textwidth, ...}` / `\begin{adjustbox}{max width=X\textwidth}` / `\resizebox` for tables, `\includegraphics[width = X\textwidth]` for figures. If the exhibit has no scaling wrapper, add an `\adjustbox{max width=X\textwidth, center}{...}` matching the style of neighboring exhibits in the same file.
2. Reduce in coarse steps first (e.g. 1.2 → 1.0), recompile (single pass), re-check the pagination.
3. Once it fits, refine in **0.01 steps** to the **largest width that still fits** (bisect between the last failing and first fitting value). Example (2026-10-15): `tab:survey_balance_sample` went 1.2 → 0.97; 0.98 still spilled the last line and a half.
4. **Floor at 0.5\textwidth**: if it still spills there, restore the original width and report the exhibit as unfixable by scaling (the note is too long — needs a `\clearpage`, note cuts, or restructuring; that is the user's call).
5. If the user wants the exhibit **larger** rather than smaller, `\enlargethispage{N\baselineskip}` immediately before the float is the vertical analogue of the side-margin width spill: it extends that one page's text block into the bottom margin, buying roughly one 0.01–0.015 width step per extra line on a full-page table (first used 2026-12-18, iZettle_fee `tab:het_made_mistake`: 4 lines bought 0.73 → 0.80). Keep the `\enlargethispage` and the width together, re-verify the note-end on the caption's page, check the log for `Overfull \vbox`, and eyeball the gap to the page footer — ~4 lines is a sensible ceiling with a 1.25in margin.
6. Caveat for the minipage style (`\adjustbox{...}{\begin{minipage}...table + note...\end{minipage}}`, used by some balance tables): the note scales **with** the table, so the note cannot split off — instead check that the whole float fits on one page, and shrink the same way if it overflows.

## All-exhibits mode

Pagination interacts: shrinking an exhibit shifts every later page, which can fix or break later exhibits. So work in document order:

1. Baseline compile; list every exhibit with its caption page and note-fit status.
2. Fix the **first** spilling exhibit completely (fix loop above), then re-check all later exhibits against the fresh PDF before touching the next one.
3. Repeat until a full pass finds no spilling exhibit. Exhibits already followed by a `\clearpage` comment noting a deliberate page break are still checked — the `\clearpage` protects the *next* exhibit, not this one's note.

## Blank pages and oversized floats (always check these too)

After the note-fit pass, scan the whole PDF for blank pages: split `pdftotext -q <root>.pdf -` output on form feeds and flag any page whose stripped text is shorter than ~45 characters (folio only). Ignore the final empty element of the split — it is an artifact of the trailing form feed, not a real page.

A blank page adjacent to an exhibit means an unbreakable block is oversized or fills its page exactly (the user's "blank ⇒ overfull" intuition, confirmed 2026-12-18). The two mechanisms seen in iZettle_fee:

- A full-page `[H]` table's trailing paragraph glue lands on the next page, and the following `\clearpage` ejects that page as a blank (blank *after* the exhibit).
- A section heading cannot be separated from a too-tall `[H]` block below it (no-break-after-heading penalty), so heading and block jump to the next page together, leaving the heading's intended page blank (blank *before* the exhibit).

Both are fixed by the same width shrink. For the minipage-note balance tables, shrink only the **table** adjustbox and leave the note minipage width alone — narrowing a note makes it taller, fighting the fix.

Figures whose notes sit *inside* the figure environment cannot note-spill (the float is unbreakable); when oversized they instead log `LaTeX Warning: Float too large for page by Xpt`. Grep the log for these after every pass. For composite panel figures built by `\input`ting a results-side tex of stacked `\includegraphics` (which has no editable width knob), wrap the panel block — not the note — in a scale box inside the existing centering environment:

```latex
\adjustbox{scale=0.96,center}{\begin{minipage}{\textwidth}
\input{../results/figures/<panel>.tex}
\end{minipage}}
```

Pick the scale so the height saved comfortably exceeds the overflow (a ~660pt panel stack at scale 0.96 saves ~26pt; the typical overflow is ~15pt).

## Helper scripts (in this skill's directory)

- `find_pages.sh <pdf> <string>` — pages containing a string.
- `check_exhibits.py <root.tex> <root.pdf> [tex ...]` — batch note-fit screening (FITS/SPILL?/NO-NOTE?); verify non-FITS rows manually, and beware captions that duplicate a main-text exhibit's caption — the checker matches the first occurrence, so check the appendix copy's own page.
- `bisect_exhibit_width.py --tex FILE --line N --root JOBNAME --caption "..." --end "..." [--coarse w1,w2,...] [--floor 0.5]` — automates the fix loop for one exhibit: edits the width on the given line, recompiles single passes, and settles on the largest 0.01-grid width whose note-end string lands on the caption's page. Run it from the root file's directory; it restores the original width if even the floor spills.

## Report and aftermath

- Write a timestamped report to the project's `.claude/` folder (`make_exhibit_onepage_YYYY-MM-DD_HHMM.md`): one row per exhibit — label, file:line of the width knob, old → new width (or "unchanged — already fits" / "unfixable at 0.5"), caption page, and note-fit status before and after.
- In chat, summarize the widths changed with file:line links.
- If a changed width deviates from the project's convention for that file (e.g. the iZettle_fee paper-side default of `max width=1.2\textwidth`), record the deviation and its reason in project memory so a later exhibit sync does not restore the convention width.
- Delete any temporary `pdftotext` output files; leave the final compiled PDF in place.
