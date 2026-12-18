---
name: anonymize-paper
description: Prepare a LaTeX paper for author-anonymized (double-blind) journal submission from a single source. Sets up a wrapper file that compiles the anonymous version of the paper (no authors, affiliations, contact details, or acknowledgment footnote) and a separate title page that pulls the title block and abstract from the paper, then scans the source and the compiled anonymous PDF for anything that identifies the authors (names, affiliations, emails, IRB and registry numbers, acknowledgments, self-citations, links, PDF document properties, raw bytes, the file name) and writes a timestamped report to the project's .claude folder. On a paper that is already set up, it rebuilds both PDFs and repeats the checks. Use when the user calls /anonymize-paper, or asks for an anonymous or blinded version of a paper, a separate title page for submission, or a check of a paper for identifying information.
argument-hint: [path/to/root.tex] [journal name or submission-guidelines URL]
---

# Anonymize a paper for journal submission

The skill produces two PDFs built from one source, plus a report:

- `<root>_anon.pdf`: the paper with the title and abstract on the first page and without authors, affiliations, contact information, or the acknowledgment footnote, and without identifying text elsewhere.
- `title_page.pdf`: the title, authors, affiliations, contact information, and acknowledgment footnote, followed by the abstract.
- `.claude/anonymize_paper_{YYYYMMDD_HHMMSS}.md`: what was changed, what was checked, and which decisions are the user's.

Rules that hold throughout:

- **Single source.** Never make an anonymized copy of the paper; a copy is out of date after the next edit. The anonymous version is the root file compiled through a wrapper that sets a flag, and the title page pulls its content from the root file by tags.
- **Small edits to the root file.** The setup adds two macros, an override block, and two pairs of comment tags. After that, the only edits are wrapping identifying text in `\nonanon{...}`. Do not reword the paper's prose without the user's approval.
- **Never edit script-generated files** (tables, number fragments). If one contains identifying text, report it and say that the generating script has to change.
- **The authors' names must not be written into this skill's folder** or into any file under version control. The search-terms file goes in a scratch folder.
- **The regular paper must be unchanged.** Step 6 verifies this by comparing the two versions.

For the scratch folder, use the session's scratchpad directory if there is one, and otherwise a new temporary folder. It is called `<scratch>` below.

## Step 1: Determine the root file and the journal

The root file is, in order of priority, the `.tex` path passed as an argument, then the `.tex` file open in the IDE; if neither exists, ask. It must be the file that is compiled (it contains `\documentclass`). If the file given is the wrapper (`*_anon.tex`), `title_page.tex`, or a file that the root inputs, find the root.

The journal is a name or URL passed as an argument or given in the conversation, or one recorded in the project's memory. If there is one, fetch its submission guidelines (and any page they link to on anonymization or the title page) and extract, quoting the page's wording:

- what the anonymous manuscript must omit, and what must stay on its first page;
- what the title page must contain and how the file must be labeled;
- rules on IRB approvals, registry numbers, links, self-citations, and supplemental appendices;
- any rule on file names or document properties;
- length and format limits that depend on what counts as the manuscript;
- other files required at submission (for example, disclosure statements).

If there is no journal, use the defaults in this skill and say in the report that the journal's own rules were not checked.

Also read the project's memory for earlier decisions on the judgment calls in Step 5, so that the user is not asked twice.

## Step 2: Scan the source

```
python <path-to-this-skill>/scripts/anon_scan_source.py "<root>.tex" --write-terms "<scratch>/anon_terms.json"
```

The script follows `\input`/`\include`/`\subfile` from the root, ignoring comments, `comment` environments, `\iffalse` blocks, and text after `\end{document}`. Its output lines:

- `SETUP`: which parts of the setup exist already (switch macros, override block, `titleblock` tags, `abstract` tags, wrapper, title page), and the bibliography backend.
- `TERMS`: search terms derived from the title block: author names and surnames, affiliations, emails and their domains, and identifiers (IRB, registry, and grant numbers, and links) found in the footnotes of the title block. Read this list. Add anything it missed with `--term "<text>"` (repeatable), for example a nickname, a second affiliation, or a lab or project name, and run the script again.
- `SWITCH`: every existing use of `\nonanon{`, `\anononly{`, and `\ifdefined\anonversion`.
- `HIT`: matches of the terms and of generic patterns (registry, IRB, acknowledgment, self-reference, hosting links) outside the title block. `[in-nonanon]` marks a match that the anonymous version already drops.
- `OWNBIB`: bibliography entries that list one of the authors, and where each is cited.
- `LINK` and `LINKS`: flagged `\url`/`\href` targets, and a count of links per domain.
- `RASTER`: included png/jpg figures.
- `WARNING`: includes or figures that were not found.

## Step 3: Set up the single-source mechanism

Skip every part that `SETUP` reports as present. Templates are in `<path-to-this-skill>/templates/`; replace `ROOT` in them with the root file's base name.

1. **Switches** (`templates/root_switches.tex`, part 1). In the root file's preamble, just above the title block, define `\nonanon{...}`, which prints its argument in the regular paper and does not print anything in the anonymous version, and `\anononly{...}`, which does the reverse.
2. **Title block tags and override** (part 2). Put `%<*titleblock>` and `%</titleblock>` on their own lines around the existing `\title`, `\author`, and `\date` commands, and paste the `\ifdefined\anonversion` block right after the closing tag. The block empties `\author` and redefines `\thanks` to drop its argument, which also removes a `\footnote` on the title, because `\maketitle` treats it as `\thanks`.
3. **Abstract tags** (part 3). Put `%<*abstract>` and `%</abstract>` around the abstract environment.
4. **Wrapper** (`templates/wrapper_anon.tex`), saved next to the root file as `<root>_anon.tex`. It defines `\anonversion` and inputs the root file. Keep its first line (`% !TEX root = ...`) and the line `\iffalse \documentclass{article} \fi`: without a `\documentclass` in the file, VS Code and Overleaf do not treat the wrapper as a main document and build the regular paper.
5. **Title page** (`templates/title_page.tex`), saved next to the root file as `title_page.tex`. Replace the marked part of its preamble with the corresponding lines of the root file's preamble: the `\documentclass` line, the encoding and font packages, geometry, setspace, footmisc, xcolor, url, and hyperref with its `\hypersetup`, plus every macro or package that the title block or abstract uses. Reproduce what the root file puts around `\maketitle`. Keep the `\ExecuteMetaDataKeepLines` command: the package's own `\ExecuteMetaData` drops line ends, which removes the space between sentences when each sentence is on its own line.

Adjustments for papers that differ from the standard layout:

- If the root file's name contains an author's surname, give the wrapper a neutral name (the PDF takes the wrapper's name), and pass it to the build script with `--wrapper`.
- If the title page is built by hand (a `titlepage` environment, or `authblk` with `\affil`), wrap each identifying piece in `\nonanon{...}` and put the tags around the whole block. Adapt the override block to the commands the paper uses.
- If `\hypersetup` sets `pdfauthor` (or hyperref is loaded with `pdfusetitle`), wrap the author value in `\nonanon{...}`.
- If the abstract cites papers, the title page needs the root file's bibliography setup as well; add it and tell the user.
- If the journal wants more on the title page (JEL codes, keywords, a data availability statement), tag that text in the root file in the same way and pull it with `\ExecuteMetaDataKeepLines`.

## Step 4: Remove identifying text outside the title block

Go through the `HIT`, `OWNBIB`, `LINK`, and `RASTER` lines.

Wrap these in `\nonanon{...}` without asking, since they identify the authors directly:

- registry numbers and links to the registry entry (the entry lists the authors);
- IRB or ethics protocol numbers and the name of the institution that issued them;
- grant numbers and funder acknowledgments outside the title footnote;
- links to the authors' own pages, repositories, or replication packages;
- an Acknowledgments section, if the paper has one outside the title footnote.

Put the surrounding space or parentheses inside the argument so that the sentence is correct in both versions, for example `on September 30, 2025\nonanon{ (\href{...}{AEARCTR-0000000})}.`

Do not change these without the user's answer; list each one as its own numbered question in the report and in the reply (use the project's recorded decisions where they exist):

1. **Partner organization or study site named in the text.** Journals differ on whether this must be removed, and removing it can change much of the paper.
2. **The registry's name and filing date** left in the sentence after the number is dropped. A referee could search the registry by date.
3. **Self-citations** (`OWNBIB` entries that are cited). The usual rule is to cite one's own work in the third person. Quote each sentence that reveals authorship ("in our earlier work"), and propose a third-person rewording; do not apply it without approval. An own entry that is uncited is not in the reference list and needs no change unless `\nocite{*}` is used.
4. **A note explaining a suppressed item.** If the user wants one (for example, a footnote saying that the registry link is suppressed for anonymous review), wrap it in `\anononly{...}`.
5. **Supplemental appendix in the same PDF or a separate file.** It must be anonymous in either case.
6. **Descriptions that identify the team indirectly**, such as a data-use agreement with the authors' institution, or a named seminar series or location of the research team.

View every `RASTER` figure that could show a name, a logo, or an institution (screenshots, photos, scanned documents, maps of a campus) with the Read tool. Statistical plots do not need to be viewed.

## Step 5: Build

```
python <path-to-this-skill>/scripts/anon_build.py "<root>.tex" --build-dir "<scratch>/anon_build"
```

Use a 10-minute timeout. The script compiles three targets from the root file's folder, each with its own output directory under the build folder, so that build files are not written into the paper's folder: `anon` (the wrapper), `title` (the title page), and `named` (the root file, for the comparison in Step 6). It reads the engine and the bibliography backend from the root file and runs the full sequence (engine, then biber or bibtex, then two more engine passes). Options: `--wrapper`, `--title-page`, `--engine`, and `--targets`.

Each target prints `RESULT <target> ok|FAILED pdf=... pages=... errors=... undefined=...`, followed by the error lines and undefined-reference warnings from its log. Fix every error and undefined reference before going on. If the `named` target fails while the root file compiled before the setup, the setup broke the paper: fix it before anything else.

## Step 6: Check the PDFs

```
python <path-to-this-skill>/scripts/anon_check_pdf.py "<scratch>/anon_build/anon/<root>_anon.pdf" --terms-file "<scratch>/anon_terms.json" --named "<scratch>/anon_build/named/<root>.pdf" --title-page "<scratch>/anon_build/title/title_page.pdf" --render-dir "<scratch>/anon_render"
```

Add `--final-name "<name>.pdf"` if the user has said what the uploaded file will be called. The script needs PyMuPDF (`pip install pymupdf`). `FLAG` lines need a fix or a decision; `REVIEW` lines need a look and are usually harmless. Go through every section:

- `FILENAME`: an author's surname in the file name is a flag. Journals rarely state a rule on this, but a file name is one more place a referee can see the names; recommend a neutral name. Names in the file names of the title page and of disclosure statements are fine.
- `METADATA`: the Title, Author, Subject, and Keywords properties and the XMP packet. A non-empty Author is a flag; fix it in the source (see Step 3).
- `FIRSTPAGE`: confirm that the title and abstract are there and that authors, affiliations, and footnotes are absent.
- `TEXT`: matches of the author-specific terms, with page numbers and context. Names, emails, and identifiers are flags. Affiliation terms are `REVIEW`, because they also match publishers and working-paper series in the reference list ("NBER Working Paper"); matches there are fine, and matches in the body are flags to raise. Generic-pattern matches (pre-registration, IRB, acknowledgment, self-reference, hosting links) are `REVIEW`: check each against Step 4.
- `LINKS`: link targets are not part of the text, so a suppressed number can survive as a link. A flagged link has to be wrapped in `\nonanon{...}` in the source.
- `RAW`: names, emails, and the operating-system user name in the file's raw bytes and inflated streams. This finds metadata carried in by figures, attachments, and link or citation destinations. A cited own paper appears here through its citation key if the key contains a surname; that is the self-citation question of Step 4.
- `STRUCTURE`: the page count and the pages where the references and appendices start. Compare with the journal's length rule, leaving out the pages that the journal does not count.
- `DIFF`: words that only one version contains. The words that are only in the named version should be exactly the title block, the acknowledgment footnote, and the text wrapped in `\nonanon{...}`. The words that are only in the anonymous version should be exactly the text wrapped in `\anononly{...}`. Fragments of words split across line or page breaks are noise. Anything else means the two versions differ somewhere unintended.
- `TITLEPAGE`: the author names and the abstract are present. A `REVIEW` line about a period followed directly by a capital letter means that the space between sentences was lost (see Step 3, item 5).
- `RENDER`: view both PNG files with the Read tool. Check that the anonymous first page only shows the title, date, and abstract, and that the title page is laid out like the paper's first page.

Fix what can be fixed in the source, then rerun Steps 5 and 6 until the only remaining items are the user's decisions.

## Step 7: Copy the PDFs and write the report

If Step 6 leaves no `FLAG` line open, copy `<root>_anon.pdf` and `title_page.pdf` from the build folder into the root file's folder, overwriting earlier builds of the same names. If a flag is open, do not copy the anonymous PDF; say so in the report, so that a PDF with identifying text is not mistaken for the anonymous version. List other PDFs in the folder whose names contain `anon` and that are older than this build (for example, a renamed copy), and say that they are out of date. Do not delete or rename them.

Write the report to the project's `.claude/` folder as `anonymize_paper_{YYYYMMDD_HHMMSS}.md` (timestamped; never overwrite an earlier report):

```markdown
# Anonymization report

- Root file: main.tex
- Wrapper: main_anon.tex -> main_anon.pdf (N pages)
- Title page: title_page.tex -> title_page.pdf (N pages)
- Journal: <name and URL, or "not specified; journal rules not checked">
- Date: YYYY-MM-DD

## Journal requirements
(quoted rules, each with its source URL)

## Changes made to the source
| File | Line | Change |
|---|---|---|

## What the anonymous version omits
(title block items, and each \nonanon passage with file and line)

## Checks
| Check | Result |
|---|---|
(build, file name, document properties, first page, text search, links, raw bytes, figures viewed, comparison of the two versions, title page)

## Open items
(numbered; flags that are still open, then the judgment calls of Step 4, each with the passage and a recommendation)

## How to rebuild
(the compile sequence for the wrapper and the title page; in VS Code, build from the wrapper file; on Overleaf, set the wrapper as the main document; the output must be <root>_anon.pdf, and if <root>.pdf is updated instead, the editor built the regular paper)
```

If the project has a memory store, record the setup and the user's decisions on the judgment calls there, so that the next run applies them.

## Step 8: Report back

Tell the user: the two PDF paths and the report path; the changes made to the root file, with line links; the result of each check in one line; and what the anonymous version omits. Put the open items at the end as a numbered list, one decision per item.

## Running again after edits

When `SETUP` shows every part in place, skip Step 3 and run Steps 2 and 4 to 8. New text that identifies the authors goes inside `\nonanon{...}`; it never goes in a second file.

## Limits

- The checks search for the authors' names, affiliations, emails, identifiers, and generic patterns. They do not judge whether the paper's content (a unique data set, a well-known working paper, a seminar history) makes the authors guessable; mention such cases if they are apparent.
- Text inside raster figures is not searched; those figures have to be viewed.
- The build script supports pdflatex, xelatex, and lualatex with biber or bibtex. A paper built with a custom latexmk or make setup may need its own build commands; keep the separate output directories.
- For a PDF that is not built from LaTeX (a disclosure statement or cover letter exported from Word), use /strip-pdf-metadata to remove document properties.
