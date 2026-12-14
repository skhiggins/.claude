---
name: paper-to-markdown
description: Convert a LaTeX paper (a root .tex file plus every tex file it \input/\includes, recursively, including script-generated tables and number fragments) into one Markdown file of the entire paper, so that LLMs and other text-based tools can read the full paper from a web page. Sections, tables, figures, and equations keep the numbers they have in the compiled PDF (read from the .aux file), tables become Markdown tables, figure images are replaced by their captions and notes, and citations and the reference list are rendered from the .bib file. Use when the user calls /paper-to-markdown with a .tex path, or asks for a markdown, plain-text, or LLM-readable version of a paper. The companion /paper-web-details writes the short <details> HTML block for the research web page.
---

# Convert a LaTeX paper to Markdown

Goal: one Markdown file with the full text of the paper as compiled, for posting on the author's website next to the PDF. The paper's own files are never modified.

## Step 1: Identify the root file and the publication status

- The root file is the argument; with no argument, use the .tex file open in the IDE. It must be the file that contains `\begin{document}`. If the folder has several candidates (e.g., `main.tex` and `main_old.tex`) and the user did not name one, ask which one.
- Decide the publication status line that will be printed under the authors (e.g., `Forthcoming, Journal of Financial Economics.` or `Published in American Economic Review 114(11): 3469-3512, 2024. DOI: 10.1257/aer.20201952. This version supersedes NBER Working Paper 12345.`). Take it from what the user said in the request. Journal, volume, pages, and DOI are facts from outside the tex files: use them only if the user supplied them or a web search confirms them, never from memory. If the status is unknown, run without `--status` and ask the user for it under "Action needed".

## Step 2: Check that the paper is compiled

The script reads `<root>.aux` to give sections, tables, figures, and equations the numbers they have in the PDF. Check that it exists and is not older than the root file:

```
ls -l "<folder>/<root>.tex" "<folder>/<root>.aux"
```

If the .aux file is missing or older than the .tex file, compile the paper first with the full sequence from the user's global instructions (`pdflatex` -> `biber` or `bibtex` -> `pdflatex` [-> `pdflatex`], with `-interaction=nonstopmode`), then continue. The script also prints a warning when any input file is newer than the .aux file.

## Step 3: Run the conversion script

The script lives in this skill's `scripts/` directory (same directory as this SKILL.md):

```
python <path-to-this-skill>/scripts/tex_to_markdown.py "<folder>/<root>.tex" --status "<status line>"
```

Options:
- `--status "TEXT"`: publication status line (Step 1). Omit when unknown.
- `--version-note "TEXT"`: one sentence, added to the note at the top, that says how the text relates to the published article. Use it for a published paper whose LaTeX source is the authors' final version without the journal's copyediting, e.g., `"The text is the authors' final version and differs from the published article only in the journal's copyediting changes."` Ask the user which changes the source does and does not include (their own proof corrections, the copyeditor's changes) before writing this sentence; do not assume.
- `--pdf-url URL`: URL of the PDF on the author's site; adds a sentence pointing to it in the note at the top.
- `--out-dir DIR`: output folder. Default: `<folder>/.claude/web/`.
- `--pandoc PATH`: pandoc executable. By default the script looks on the PATH and then in the usual install locations, including the copy bundled with RStudio/Quarto. If none is found, tell the user to install pandoc (https://pandoc.org/installing.html); do not install it yourself without asking.
- `--no-aux`: convert without an .aux file (references are then printed as `[unresolved reference: label]`). Use only if the paper cannot be compiled.
- `--no-citeproc`: leave citations unrendered. Use only if the .bib file is unavailable.

Outputs, all in the output folder:
- `<root>.md`: the paper. This is the file to post.
- `<root>_flat.tex`: the flattened LaTeX (all inputs expanded, comments and `comment` environments removed).
- `<root>_pandoc.tex`: the pre-processed LaTeX given to pandoc, for debugging.

What the script does:
1. Expands every `\input`, `\include`, and `\subfile` recursively and removes comments the way TeX does (a `%` also removes the line break after it, so number fragments ending in `%` are inlined without a space).
2. Replaces `\ref`, `\eqref`, `\autoref`, and `\cref` with the numbers in the .aux file; numbers section headings, including appendix letters; appends the equation number to labeled equations.
3. Rewrites each figure and table float as a bold line `Table N: caption` followed by the table or the figure notes. Each `\includegraphics` becomes `[Image omitted: <file name>]`, with only the file's base name (e.g., `state_GDP_2021_nooil.eps`) and no folder path; subfigure captions become `Panel (a): ...` lines.
4. Simplifies table markup (column specifications, `\cmidrule`, `\makecell`, `\multirow`, longtable headers) so that pandoc can parse the tables, then runs pandoc (`gfm` output with `$...$` math) with `--citeproc` and the .bib file(s) named in the preamble.
5. Moves the reference list to where `\printbibliography` or `\bibliography` was, keeps footnotes at the end, and writes a header with the title, authors, status line, and a note that the file was generated from the LaTeX source.

## Step 4: Check the summary the script prints

The script ends with `No problems detected.` or with a list of problems. Handle each kind as follows; never edit the paper's tex, table, or number files to make the conversion work.

- **MISSING INPUTS**: an `\input` file was not found. The corresponding text, number, or table is absent from the Markdown. Report each one to the user; do not post the file until they are resolved.
- **UNRESOLVED REFERENCES** / **FLOATS WITHOUT A NUMBER**: the label is not in the .aux file. Usually the paper needs recompiling (Step 2). A float that has no `\label` in the source legitimately has no number; report it.
- **CITATION KEYS NOT FOUND IN THE BIB FILE**: report the keys; the citation appears as the bare key in the output.
- **LATEX COMMANDS LEFT IN THE OUTPUT**: custom macros or packages that pandoc did not understand. Open the Markdown at a few of the listed commands (Grep for them) to see how they render. If the text is readable, report the count; if content is lost or garbled, report the passages and say that the script needs a rule for that command (add the rule to `scripts/tex_to_markdown.py` only if the user agrees, and then in both this folder and any other copy of the skill).
- **OTHER PANDOC WARNINGS**: read them; most concern skipped layout commands and are harmless. Report any that mention dropped content.
- **WARNING: the .aux file is older...**: recompile and rerun.

## Step 5: Spot-check the output

Read these parts of `<root>.md` with the Read tool and compare them against the source (`<root>_flat.tex`) or the PDF:

1. The first 40 lines: title, authors, status line, abstract, and the author note.
2. The heading list (`Grep` for `^#` with line numbers): section numbers and appendix letters must match the paper.
3. Two tables: one simple and one with panels or spanning headers. Check that every row and column is present and that numbers are in the right columns. Spanning headers (`\multicolumn`) lose their span: the label appears once, in the first of the columns it covered.
4. One figure with subpanels: caption, panel captions, and notes.
5. One displayed equation and the sentence that refers to it by number.
6. The start of the reference list and the last footnote.

If a compiled PDF exists, an optional stronger check is to sample word sequences from the PDF text and test whether they occur in the Markdown; expect most misses to come from figure axis labels, citation style, and math symbols.

## Step 6: Report

Reply with: the path of `<root>.md` as a markdown link; its size (lines, words); the counts from the summary (input files, tables, figures, images omitted); every problem from Step 4 and what was done about it; and the known differences from the PDF that apply:

- Figure images are omitted; only captions, panel captions, and notes are kept.
- Citations are rendered by pandoc in Chicago author-date style, so author lists can differ from the PDF (e.g., "Berg et al. 2020" where the PDF lists all authors), and the reference list formatting differs from the paper's biblatex or natbib style.
- Table layout is simplified: spanning headers lose their span, and rules, alignment, and font sizes are dropped.
- `\paragraph` headings appear as low-level headings (`#####`).

Then, under "Action needed", list anything the user must supply (status line, missing files) and remind them that journals differ in which version of a paper an author may post, so the copyright policy of the journal should be checked before the full text of a published paper goes online.

## Notes

- **Posting on a GitHub Pages (Jekyll) site.** GitHub Pages enables the `jekyll-optional-front-matter` plugin by default, which turns every Markdown file without front matter into a rendered HTML page in addition to serving the raw file; a theme whose navigation lists all pages with a title will then show the paper as a menu item. Before the file is pushed to such a site, check that the site's `_config.yml` contains `optional_front_matter:` with `enabled: false` (the setting documented in the plugin's README), and tell the user if it does not. After the push, check both that `<site>/assets/md/<name>.md` returns the raw file and that the navigation bar of the live site has no new item.
- The Markdown and the two intermediate files are generated output: regenerate them with the script after the paper changes, and do not edit them by hand (a manual fix would be lost on the next run).
- `scripts/flatten_tex.py` is shared with the `paper-web-details` skill, which keeps an identical copy; change both together.
- The paper's text may contain unpublished results. Do not send it to any external service; pandoc runs locally.
