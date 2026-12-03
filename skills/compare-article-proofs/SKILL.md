---
name: compare-article-proofs
description: Compare a journal's article proofs (a PDF, plus the publisher's tex export of the proofs if available) against the version we submitted (a folder with the tex files and everything they input), and write a timestamped markdown report of every difference. Checks that the text matches verbatim, numbers match exactly, tables and figures are correct, author names and affiliations are correct, the acknowledgment footnote is verbatim, formulas are typeset correctly, and references are correct (ignoring style-guide formatting such as abbreviated journal names). Uses scripts for a token-level diff of the two sources and reads every proof page as an image. Use when the user calls /compare-article-proofs with the proofs PDF, optionally the proof tex, and the submitted folder, or asks to check article proofs, page proofs, or galleys against the submitted or accepted version.
---

# Compare article proofs against the submitted version

Goal: find every difference between the proofs and what we submitted, so the authors can send the publisher a complete list of corrections. The submitted version is the ground truth. This skill reports; it never edits the proofs, the submitted folder, or the paper.

Three sources of evidence about the proofs are used, and they serve different purposes:

1. **Proof tex** (optional input): the publisher's source. It gives the exact words, numbers, table cells, math, and reference data, so it is the basis for the mechanical comparison when it is supplied.
2. **Text layer of the proof PDF** (present in some proof PDFs, absent in others): the printed text, including what the publisher's macros generate (citations as "Author (Year)", cross-reference numbers).
3. **Page images of the proof PDF** (always available): what will be printed. Layout, figures, the rendering of formulas and special characters, and table alignment can only be checked here.

Two rules hold throughout:

- A script-generated list of differences is the starting point for the text, numbers, tables, and references. Single changed characters are easy to miss when two long documents are read side by side, and a token-level diff lists all of them.
- A difference found in the proof tex is checked on the page image before it is reported, and every page image is read whether or not the diff found anything on that page.

This is a long task. Keep a running draft of the report and add to it as each step finishes, so that nothing is lost if the context is summarized.

## Step 1: Identify the inputs

The arguments are, in any order:

- **Proofs PDF** (required): the `.pdf` argument.
- **Proof tex** (optional): a `.tex` file argument. Publishers' online proofing systems (e.g., Elsevier Proof Central) can export it.
- **Submitted folder** (required): the directory argument. It holds the tex files we submitted and the files they use (tables, number fragments, figures, `.bib`, class and style files).

In the submitted folder, find the main file: the `.tex` with `\documentclass` whose title matches the proofs. If several files qualify (e.g., `main.tex` and `online_appendix.tex`), determine from the proofs which of them the proofs contain; an online appendix that the publisher posts as a separate supplementary file is not in the proofs and is not checked (say so in the report). If the choice is unclear, ask.

If the submitted manuscript is anonymized, the author names, affiliations, and acknowledgment are in a separate title page file. Look for it in the folder; if it is not there, ask the user for it before Step 10.

Treat the submitted folder and the proofs as read-only.

## Step 2: Prepare the submitted version

All working files go in `<project>/.claude/compare_article_proofs/` (`<project>` is the project root: the nearest folder above the proofs PDF that contains `.claude`, otherwise the working directory). This folder only holds files that belong to this skill. Generated files from an earlier run are overwritten; the map files of Step 4 (`map_proof.txt`, `map_submitted.txt`) are kept and reused if they exist, after checking that their rules still fit the proof tex. Below, `$WORK` is this folder and `$SKILL` is the directory of this SKILL.md.

1. **Compile a scratch copy**, so that the cross-reference numbers (`.aux`), the formatted reference list (`.bbl`), and a PDF of exactly what we submitted are available. Never compile inside the submitted folder.

   ```
   rm -rf "$WORK/submitted_build"
   cp -r "<submitted folder>" "$WORK/submitted_build"
   cd "$WORK/submitted_build"
   pdflatex -interaction=nonstopmode <main>.tex
   bibtex <main>          # or: biber <main>, if the preamble loads biblatex
   pdflatex -interaction=nonstopmode <main>.tex
   pdflatex -interaction=nonstopmode <main>.tex
   ```

   Use absolute paths in later commands, since the `cd` here is only for the build. Check the log for undefined references and citations. If the copy does not compile, find out why from the log; if it cannot be fixed without changing the source, continue without it, use any `.aux` and `.bbl` files already present in the submitted folder, and record in the report which checks lost their basis (cross-reference numbers, the formatted reference list, visual comparison with the submitted PDF).

2. **Flatten and normalize the source.**

   ```
   python "$SKILL/scripts/prep_tex.py" "<submitted folder>/<main>.tex" "$WORK/submitted" \
     --aux "$WORK/submitted_build/<main>.aux" [--aux <other .aux written by the build>]
   ```

   This writes `submitted.flat.tex` (comments removed, every `\input` expanded, so number fragments are inline) and `submitted.norm.txt` (normalized and split into segments: front matter, body, one segment per table and figure, bibliography). Pass every `.aux` file that holds labels the paper cites, including the aux of an external document (e.g., an online appendix cited through `xr`). Read the script's summary: the list of segments, unresolved references, and inputs it could not find. If the paper uses a custom input macro that the script did not detect (inputs "not found" or left in the text), pass `--input-macro NAME=TEMPLATE` (see the script's docstring).

3. **Convert the compiled PDF to text**, for looking up how the submitted version prints a passage (citations, cross-references) and for the PDF route in Step 4:

   ```
   python "$SKILL/../read-pdf/scripts/pdf_to_txt.py" "$WORK/submitted_build/<main>.pdf" "$WORK/submitted_pdf.txt"
   ```

## Step 3: Prepare the proofs

1. **Check for a text layer and render every page.**

   ```
   python "$SKILL/scripts/render_pages.py" "<proofs>.pdf" "$WORK/pages_proof" --tiles 2x2
   ```

   The script prints, per page, the number of characters in the text layer and the resolution of the page image, and a verdict: "text layer" or "image only". (A PDF made with "Print to PDF" from a browser is image only.) It writes one PNG per page and four enlarged tiles per page. If the PDF has a text layer, also convert it:

   ```
   python "$SKILL/../read-pdf/scripts/pdf_to_txt.py" "<proofs>.pdf" "$WORK/proof_pdf.txt"
   ```

2. **If a proof tex was supplied**, read its first 200 lines and skim the rest to learn the publisher's markup (front matter macros, cross-reference macros, table and figure macros, how the reference list is stored), then prepare it the same way, with the aux files of the *submitted* build (publishers often keep our labels and hard-code other cross-references as numbers):

   ```
   python "$SKILL/scripts/prep_tex.py" "<proofs>.tex" "$WORK/proof" \
     --aux "$WORK/submitted_build/<main>.aux" [--aux ...] [--map "$WORK/map_proof.txt"]
   ```

   Also grep the proof tex (the original file; comments are stripped from the flattened one) for author annotations and query markers, e.g. `authornote`, `QUERY`, `AQ`, and keep the list for Step 12. Annotations the authors already entered in the proofing system mean the tex may be newer than the PDF.

3. **Confirm that the proof tex and the proof PDF are the same version.** Compare the proof date in the tex, if any, with the PDF, and look up five passages from different parts of the tex (include a number and a table cell) on the page images. If they disagree, tell the user which file appears newer and treat the PDF as what will be printed.

4. **Decide the basis of the text comparison** and state it at the top of the report:

   | Proof tex | PDF text layer | Basis |
   |---|---|---|
   | yes | yes | tex diff and PDF-text diff (both routes of Step 4) |
   | yes | no | tex diff; every reported difference confirmed on the page images |
   | no | yes | PDF-text diff |
   | no | no | none |

   In the last case there is no machine-readable proof text. Stop and tell the user, and ask whether they can export the proof tex or a PDF with a text layer from the proofing system. If they cannot, the comparison has to be a visual read of the page images against the submitted text (use OCR if a working OCR tool is installed, and diff its output with the PDF route); state prominently in the report that single changed characters are easy to miss in a visual read.

## Step 4: Run the mechanical diff

**Tex route** (proof tex supplied):

```
python "$SKILL/scripts/diff_text.py" "$WORK/submitted.norm.txt" "$WORK/proof.norm.txt" "$WORK/diff_tex.md"
```

Most hunks of the first run are markup that only one side uses (`\tabref{x}` against `Table~\ref{x}`, the publisher's table macros, a different URL macro). Reconcile this markup with a **map file**, as follows. Do not skip such hunks by eye.

1. Read the "Repeated patterns" table at the top of `diff_tex.md`.
2. For each pattern that is purely a difference in markup, add a rule to `$WORK/map_proof.txt` (for publisher macros) or `$WORK/map_submitted.txt` (for our own macros, e.g., a `\newcommand` used in the text). The format is one rule per line, `PYTHON_REGEX ==> REPLACEMENT   ## note`, with the regex written exactly as `re.sub` takes it. `$SKILL/maps/elsevier_proof_central.txt` is a worked example for Elsevier proofs; copy and adapt it when the proof uses those macros.
3. Rerun `prep_tex.py` with `--map` for the side whose map changed, then `diff_text.py`. The script prints how many times each rule applied; a rule that applied 0 times is wrong or unnecessary.
4. Repeat until the remaining repeated patterns are differences in content or house style.

Map rules may only say that two pieces of markup print the same thing. Never write a rule for words, numbers, punctuation, spacing, capitalization, dashes, or digit grouping: those are differences to report, however systematic. List every rule in the report's appendix. When a rule replaces a publisher macro that generates printed text (e.g., a macro that prints "Fig. 1"), check on the page images in Step 6 what it prints. A rule that maps a publisher symbol macro to a plain character (e.g., a minus-sign macro to a hyphen) hides places where the publisher left the plain character; grep the proof tex for the plain form next to digits and compare the two forms on the page images.

**PDF route** (proof PDF has a text layer):

```
python "$SKILL/scripts/diff_text.py" "$WORK/submitted_pdf.txt" "$WORK/proof_pdf.txt" "$WORK/diff_pdf.md"
```

This compares the printed text of the two PDFs. Lines that recur at the top or bottom of many pages (running heads, page numbers) are dropped and listed. Expect more noise than in the tex route: different line breaks and hyphenation, floats and footnotes in different places (paired under "Moved blocks"), and font-encoding artifacts. When both routes are available, use the tex route to settle what the content is and the PDF route to find differences in what is printed that the tex does not show (generated citations and cross-reference numbers, dropped characters, missing footnotes).

**Reading the diff file.** It has a segment table (a table or figure whose row says "0 (identical)" matched token for token, including every non-empty cell and the notes), the repeated patterns, a table of numbers whose counts differ between the two documents, and then every hunk with an ID, tags, line numbers in the two input files (and pages, for PDF text), the nearest heading, and context, with the differing tokens between `⟦ ⟧`. Tags: `number`, `number,digit-grouping`, `text`, `punct`, `spacing`, `case`, `markup`, `parbreak`, `only-in-submitted`, `only-in-proof`.

## Step 5: Classify every hunk

Go through all hunks, in order, without sampling. For each, find the passage on the proof page image and assign one class:

- **A. Correction needed**: an error or a change of substance. Examples: a changed, missing, or added word or number; a changed sign or symbol; garbled text (e.g., "rAppendixegression"); a space before punctuation or inside a number; a citation command changed so that the printed form changes (`\citep` to `\citet`); a wrong cross-reference; a dropped or duplicated sentence; paragraphs merged or split; a footnote missing or attached to a different place; lost emphasis that mattered.
- **B. Copyedit**: a deliberate-looking edit to wording, punctuation, spelling, capitalization, or hyphenation that the authors may accept or reject. Report every instance.
- **C. Systematic house style**: the same mechanical change applied throughout (e.g., spaces added around em dashes, the period moved outside closing quotation marks, thousands separators removed from four-digit numbers, en dashes in number ranges, sentence-case headings). Report one row per pattern with its count, two or three examples, and the hunk IDs or locations of all instances. Within a pattern, single out instances where the rule was applied inconsistently or where it changes meaning (inside a quotation, a variable name, a table where other numbers keep their separators).
- **D. No visible difference**: markup that prints identically, or an extraction artifact (PDF route). Not listed individually; give the count and the kinds.

Rules for classifying:

- A `spacing` hunk from the tex route may or may not be visible in print (a number that sits on its own source line prints with a space before the punctuation that follows it). Look at the enlarged tile of the page before deciding between A and D.
- No hunk tagged `number` goes to class D without looking at the page image.
- When unsure between A and B, use A and say why it might be deliberate.
- For each class A and B item, record the proof location (page, column, section) and the submitted source location. Find the source line by grepping the submitted folder for a distinctive phrase next to the difference, and cite it as a markdown link with the line number.

**Numbers.** The user's requirement is that numbers match exactly, so make the check explicit: (1) every hunk tagged `number` is listed in the report's Numbers section with its class; (2) every row of "Numbers whose counts differ" is explained by listed hunks, and any row that is not explained is investigated until it is; (3) numbers that are absent from the diffed sources are checked in the visual pass: cross-reference numbers, equation and footnote numbers, years in printed citations, and numbers inside figures.

## Step 6: Read every proof page as an image

Read the PNG of every page, in order, with the Read tool, and the enlarged tiles wherever print is small (tables, footnotes, formulas, reference list). Do not skip pages on which the diff found nothing. On each page check:

1. The page is complete: nothing cut off, overlapping, or missing at a column or page break.
2. Section headings: wording, level, and numbering agree with the submitted structure.
3. Printed citations: author names and year agree with the reference list and with what the submitted PDF prints at the same place (look the sentence up in `submitted_pdf.txt`); year suffixes (2020a, 2020b) are consistent.
4. Cross-references: each "Table N", "Fig. N", "Section N", "Eq. (N)", and "Appendix X" has the number that the submitted version prints (the resolved numbers are in `submitted.norm.txt`) and points to the right object in the proof; there is no "??".
5. Footnotes: markers are at the same places, the numbering is consecutive, and each footnote's text is on the page.
6. Special characters: accented letters, quotation marks, dashes, percent and currency signs, math symbols in running text, sub- and superscripts.
7. Typography that changes meaning or looks wrong: italics or bold lost or added, a number separated from its unit or sign by a line break, a wrongly hyphenated word at a line end, a space before punctuation.
8. Items the publisher added (running head, short title, DOI, dates received and accepted, article number, copyright line): collect them for Step 10.

Record each finding with its page and column.

## Step 7: Tables

For each table in the proofs:

1. **Content, mechanically.** With a proof tex, the table's segment in `diff_tex.md` compares the non-empty cells row by row, and the caption and notes word by word. Classify its hunks as in Step 5. Without a proof tex, compare the table's text from `proof_pdf.txt` cell by cell with the `ROW | ...` lines of the same table in `submitted.norm.txt`.
2. **Layout, visually.** Render the page of the submitted PDF that shows the table (`render_pages.py "$WORK/submitted_build/<main>.pdf" "$WORK/pages_submitted" --pages N --tiles 2x2`; find N by the caption in `submitted_pdf.txt`) and compare it with the proof tiles. The mechanical comparison drops empty cells, so a value shifted to the wrong column or row is only visible here. Check: every value under the right column and in the right row; spanning headers over the right columns; panel titles and column numbers; signs (a minus sign present and distinct from a hyphen); parentheses, brackets, and stars; decimal alignment; rules between panels; the table number, title, and notes; and, for a table that continues on another page, repeated headers and no row lost or duplicated at the break.
3. Count the tables and check their order and numbering against the submitted version.

If the print in the page image is too small to read cell by cell (e.g., an image-only PDF at 150 dpi), say in the report which tables could not be verified visually cell by cell and that their content was only verified from the proof tex.

## Step 8: Figures

For each figure and subfigure in the proofs:

1. Identify the submitted graphics file(s) from the `\includegraphics` lines of the figure's segment in `submitted.norm.txt`.
2. View the submitted graphic (Read a PNG or JPG directly; for a PDF graphic run `render_pages.py` on it, or render the page of the submitted PDF that shows it) and the proof page and tiles.
3. Check: it is the same image (the right figure under the right caption, and the current version of it); panels are in the same order with the same panel labels and subcaptions; nothing is cropped; axis titles, tick labels, legends, and annotations are present, legible, and unchanged; no glyphs are missing or substituted; lines, markers, colors, and shading remain distinguishable; the aspect ratio is not distorted; the image is not visibly pixelated.
4. Check the figure number, the caption title, and the notes (word for word, from the figure's segment in the diff), and that the figure is placed after, and near, its first mention.

For an image-only proof PDF, a judgment about the figures' print resolution is not possible; say so.

## Step 9: Formulas

1. List every display equation (and its number) in `submitted.flat.tex`, and note the inline math expressions that are more than a single symbol.
2. With a proof tex, the math is part of the diff: review every hunk that lies inside math. A changed symbol, index, exponent, delimiter, operator, or `\text{}` content is class A. Different line breaks and alignment points in a display equation are expected when a wide equation is reset for a narrower column; check that each break falls before a binary operator, that no term is split, and that the equation number is on the intended line.
3. Compare every display equation visually, symbol by symbol, between an enlarged tile of the proof page and the rendering of the same equation in the submitted PDF: sub- and superscripts at the right level; hats, bars, and tildes; Greek letters; fraction bars; limits of sums and integrals; matching delimiter sizes; minus signs; upright type for text and operator names and italics for variables; the equation number; and references to the equation in the text. Text extraction of math is unreliable, so this visual comparison is required even when the sources agree.
4. Check inline math during the visual pass: variables are in math italics, and indices and exponents are present (e.g., an R-squared printed with its exponent).

## Step 10: Authors, affiliations, acknowledgment, and other front matter

Compare the front matter directly: read the `frontmatter` segment (or the title page file) of the submitted version, the front matter of the proof tex, and the first proof page with its tiles. The front matter hunks in the diff are mostly markup; use them as a cross-check.

- **Author names**: order; spelling, including accents; middle initials; and the split into given name and surname. Publishers tag the two parts separately for indexing (visible in the proof tex markup or as colors or highlighting in the proof PDF), and the split is a common error for compound surnames. Report the split the proof uses for each author.
- **Affiliations**: wording, order, city, state, and country of each; which affiliation markers each author has; the corresponding author and their address; email addresses; ORCID identifiers.
- **Title**: wording verbatim. A change of capitalization style (title case to sentence case) is house style; report it once.
- **Abstract, keywords, JEL codes**: verbatim, from the diff.
- **Acknowledgment footnote**: compare word by word, and report *every* difference from what we submitted, including punctuation, a reformatted URL, funder names that the publisher tagged or rearranged, and sentences that the publisher added, removed, or moved to another section (e.g., a declaration of interest moved under its own heading). Quote the submitted text and the proof text in full in the report, then list the differences; if there are none, state that the footnote is verbatim.
- **Items added by the publisher**: author contribution (CRediT) statement, data availability statement, declaration of competing interest, funding statement, dates received/revised/accepted, DOI, running head, highlights, supplementary-material section. We did not submit these, so they cannot be compared; list each with its content so the authors can confirm it (e.g., the roles assigned to each author).

## Step 11: References

**With a proof tex**, build the side-by-side file:

```
python "$SKILL/scripts/compare_refs.py" --bbl "$WORK/submitted_build/<main>.bbl" \
  --bib "$WORK/submitted_build/<file>.bib" --proof-tex "$WORK/proof.flat.tex" \
  --map "$WORK/map_proof.txt" --submitted-flat "$WORK/submitted.flat.tex" \
  --out "$WORK/refs_side_by_side.md"
```

It matches entries by citation key and shows, for each, our entry as printed in the submitted version, our `.bib` fields, the proof's entry, and mechanical flags. Its header lists entries missing from either list, keys cited in the text but absent from the list, and whether the order agrees. Then:

1. Read every entry of `refs_side_by_side.md`, flagged or not, and compare: all author names (spelling, order, number of authors), year, title wording, the journal or book (the same one, however abbreviated), volume, issue, pages, publisher or institution, working-paper series and number, DOI or URL.
2. Read the reference-list pages of the proof as enlarged tiles and compare how each entry is printed with the same entry in the submitted PDF. The printed entries show what the fields do not: a field that is stored but not printed, a wrong label (e.g., a working-paper number printed as an arXiv identifier), garbled characters, two entries run together, the order of entries, and the a/b suffixes.

**Without a proof tex**, compare the reference list in `proof_pdf.txt` (or on the page tiles) entry by entry with `<main>.bbl`.

**What to report.** Any difference in the bibliographic facts: a name, year, title word, journal, volume, issue, pages, publisher, series, number, DOI, or URL that differs, is missing, or was added; an entry missing or added; a publication status the publisher updated (working paper replaced by the published version, "forthcoming" replaced by a year): the publisher may be right, and the authors need to confirm it.

**What not to report**, because it is the journal's reference style: abbreviated journal names; the format of author names (initials, inversion, "and" against "&"); the order and punctuation of fields; title capitalization; italics and bold; how volume, issue, and pages are formatted; the form of DOI links. If the style drops a field uniformly (e.g., no issue numbers anywhere) or truncates long author lists uniformly, say so in one line and do not list the entries. If a "style" change is only applied to some entries, report those entries.

If an error in a reference is also in our submitted list (it comes from our `.bib`), the proof matches what we submitted; record it under "Issues present in both versions" (section 14 of the report), since the proofs are the last chance to fix it.

## Step 12: Publisher queries and notes already entered

- Find the publisher's queries to the authors (often a list on the first or last page of the proof PDF, keyed Q1, Q2, ..., with markers in the text or in the proof tex). List each one verbatim with its location, and give the answer when the submitted files determine it (e.g., "confirm the given names and surnames", "provide the volume for reference X"); otherwise mark it as needing the authors.
- List the annotations the authors already entered in the proofing system (from Step 3). For each finding in the report that such an annotation already covers, say so, so the authors do not enter it twice.

## Step 13: Completeness counts

Count in both versions, and report the two counts side by side: sections and subsections (and compare their titles), footnotes, display equations, tables, figures and subfigures, reference-list entries, and citation commands in the text. Any count that differs is a finding to explain.

## Step 14: Write the report

Write `<project>/.claude/compare_article_proofs_<YYYY-MM-DD_HHMM>.md` (timestamp of the run; never overwrite an earlier report). Structure:

```markdown
# Proof check: <paper title> (<journal>)

- Proofs PDF: <path> (<n> pages; text layer / image only at <dpi> dpi)
- Proof tex: <path> / not supplied
- Submitted version: <folder>, main file <file>; scratch copy compiled: yes / no (<why>)
- Basis of the text comparison: <tex diff / PDF-text diff / both / visual read>
- Limitations: <what could not be checked and why; "none" if none>
- Date: YYYY-MM-DD

## Summary
<Counts for sections 1-3, then the corrections that matter most, in order of importance.>

## 1. Corrections to request
| # | Proof location | Submitted | Proof | What is wrong | Submitted source | Already noted by authors? |

## 2. Copyedits to accept or reject
| # | Proof location | Submitted | Proof | Submitted source |

## 3. Systematic house-style changes
| # | Pattern | Count | Examples | All instances | Inconsistent or problematic instances |

## 4. Numbers
<Statement of what was compared; every number difference with a cross-reference to its row in sections 1-3; reconciliation of the "numbers whose counts differ" table; result of the visual check of cross-reference, equation, footnote, and citation-year numbers.>

## 5. Tables
<One subsection per table: content result (identical, or the differences), layout result, what could not be verified.>

## 6. Figures
<One subsection per figure: submitted file(s), result of each check.>

## 7. Formulas
<One entry per display equation, then inline math.>

## 8. Author names and affiliations
<Table: submitted against proof for each author (name, given/surname split, affiliations, email, ORCID) and each affiliation.>

## 9. Acknowledgment footnote
<Submitted text in full; proof text in full; numbered list of every difference, or "verbatim".>

## 10. Title, abstract, keywords, and items added by the publisher

## 11. References
<Differences by entry; one line stating what was treated as reference style and not reported; missing or extra entries; citations without entries.>

## 12. Publisher queries
## 13. Notes the authors already entered in the proofing system
## 14. Issues present in both versions
<Errors noticed in the submitted version that the proof reproduces. Not searched for systematically.>
## 15. Not checked or not verifiable

## Appendix: how the comparison was run
<Commands run; the map rules, with the number of times each applied; hunk counts by tag and by class; paths of the diff and side-by-side files.>
```

Writing rules for the report:

- Quote the submitted and the proof wording verbatim, with enough surrounding words to locate the passage, and mark the difference in bold.
- Give proof locations as page, column, and section or exhibit ("p. 7, right column, Section 4.2"; "Table 2, row 'Credit limit'"), using the page numbers of the proof PDF file.
- Cite every submitted source location as a markdown link with a line number, relative to the report file (the report is in `.claude/`, so a file in the submitted folder is `../<submitted folder>/<file>#L<line>`). If the difference is in a script-generated file (a table or a number fragment), cite that file and note that it is generated.
- Number the rows in sections 1-3 consecutively (1.1, 1.2, ...; 2.1, ...) so the authors can refer to them.
- State facts directly; when something could not be verified, say what would be needed to verify it.

## Step 15: Report back

In dialog, give: the report's path as a link; the basis of the comparison and its limitations; the counts of corrections, copyedits, and house-style patterns; the corrections that matter most; and anything needed from the user (a missing title page, a proof tex or a PDF with a text layer, a decision on house-style changes). Do not enter anything in the publisher's proofing system and do not edit any file other than the report and the working folder.

## Notes

- **Scripts** (in `scripts/`; each has a docstring with its options): `prep_tex.py` (flatten, normalize, segment), `diff_text.py` (token-level diff of two `.norm.txt` files or two PDF-text files), `compare_refs.py` (reference lists side by side), `render_pages.py` (text-layer check and page images), `texutil.py` (shared helpers). `maps/elsevier_proof_central.txt` is an example map.
- **Parallel work.** Steps 6 to 11 are independent once Steps 2 to 4 are done, and may be delegated to parallel subagents, one per step, each given the paths of the working files and that step's instructions in full. Subagents return their findings as text in their final message (they may be unable to write files), so ask for the full findings there and copy the key facts into a notes file in the working folder as each one returns. Before a subagent's finding goes into sections 1 or 2 of the report, confirm it against the page image and the submitted source.
- **Rechecking after corrections.** When the publisher sends revised proofs, run the skill again on the new files; the earlier report lists the corrections to look for, and the map files from the earlier run are reused.
