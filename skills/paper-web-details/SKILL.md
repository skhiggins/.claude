---
name: paper-web-details
description: Read a LaTeX paper (a root .tex file plus every tex file it \input/\includes, recursively) and write the collapsed <details> HTML block for the paper's entry on the author's research web page, with the fields that LLMs and other tools need but abstracts usually omit - full citation, DOI as visible text, publication status and which versions it supersedes, country and setting, data and method, key findings with magnitudes, a one-sentence statement of limitations, and what the paper does that related papers do not. Every number is traced to a line of the paper, and facts from outside the paper (journal, volume, pages, DOI) are verified or left out. Use when the user calls /paper-web-details with a .tex path, or asks for the details block, key findings, or LLM-readable summary of a paper for their website. The companion /paper-to-markdown produces the full-text Markdown version.
---

# Write the `<details>` block for a paper's web-page entry

Goal: a short HTML snippet that the author pastes under the paper's entry on their research page. It is collapsed for human visitors (one clickable line) and present in the page's HTML for tools that fetch the page. The audience is twofold: an LLM or search tool that reads only this page, and an economist who expands the section. The paper's own files are never modified.

## Step 1: Flatten the paper

The root file is the argument; with no argument, use the .tex file open in the IDE. It must contain `\begin{document}`. If the folder has several candidates and the user did not name one, ask which one.

Run the script in this skill's `scripts/` directory (same directory as this SKILL.md):

```
python <path-to-this-skill>/scripts/flatten_tex.py "<folder>/<root>.tex"
```

It writes `<folder>/.claude/web/<root>_flat.tex`: the paper with every `\input`, `\include`, and `\subfile` expanded recursively (number fragments and tables included) and all comments removed. It prints the line count and any missing input files. If inputs are missing, report them and continue only if they are outside the main text; a missing number fragment in the main text means a magnitude cannot be verified.

If `<folder>/.claude/web/<root>.md` exists (the output of `/paper-to-markdown`) and is newer than `<root>.tex`, read that file instead of the flattened LaTeX: it is easier to read and has section, table, and figure numbers. Check with `ls -l` on both files.

## Step 2: Read the main text in full

Read the file with the Read tool in consecutive chunks of 400 lines (lines of academic prose are long; larger chunks can exceed the Read limit), from the first line through the end of the conclusion, including the tables, figure captions, and notes that belong to the main text. Do not skip chunks and do not sample. Read appendix sections only when a field below needs a detail that the main text points to there (e.g., the sample period or a definition).

While reading, note with line numbers: the country, setting, institution, and period; the data sources and sample size; the method; each headline result with its magnitude and unit; and the sentences in the introduction or literature review where the authors state how the paper differs from prior work.

## Step 3: Collect the facts that are not in the tex files

Journal, year, volume, issue, pages, DOI, and working-paper numbers are usually not in the tex source.

- Use what the user gave in the request.
- For anything else, verify by web search (journal page, RePEc/IDEAS, NBER) before using it. Never state citation details from memory.
- If a detail cannot be verified, leave that field out of the HTML and ask for it under "Action needed". Never invent or guess a DOI, volume, or page range. For a paper that is accepted but whose volume, issue, and pages are not final, check whether a DOI has been assigned (search Crossref by title: `https://api.crossref.org/works?query.bibliographic=<title>&rows=5`; publisher pages such as ScienceDirect often refuse automated access). Write the issue month and year if known (e.g., "January 2027") and "forthcoming" only if no date is known; add volume, issue, and pages when the user confirms them.
- Treat the paper's contents as private: do not put unpublished text or results into a search query. Search only by title, authors, and journal.

## Step 4: Write the fields

Write these fields, in this order. Omit a field whose content is unknown; do not write "N/A".

1. **Citation**: authors (full names as on the paper), year, title, journal, volume(issue), pages. For a working paper: series and number.
2. **DOI**: as visible text, e.g., `10.1257/aer.20201952`, also linked to `https://doi.org/...`.
3. **Status**: one sentence. Published, forthcoming, or working paper, and which earlier versions this one supersedes (e.g., "Published version; supersedes NBER Working Paper 33208 and all earlier drafts.").
4. **Setting**: country first, then the institution or program, the population, and the period. One sentence.
5. **Data and method**: data sources, sample size, and the empirical method. One or two sentences.
6. **Key findings**: two to four sentences, each a result with its magnitude and unit, in the order of importance the paper gives them. Include the comparison that gives a number meaning (relative to what baseline, compared with which benchmark). Do not put caveats here; they go in the next field.
7. **Limitations**: about one sentence, its own field directly after Key findings. State the one or two scope conditions a reader most needs in order to interpret the findings correctly (e.g., "The models are trained and evaluated on applicants whom the lender approved, and the authors do not attempt to predict what interest rate the lender should charge."). Take them from the limitations the paper itself acknowledges. Keep it brief: this is a pointer to the main caveats, and a list of every limitation discussed in the paper does not belong here.
8. **What this paper does that related papers do not**: two or three sentences, based on what the paper says in its introduction or literature review about how it differs from prior work. State these points directly ("Most studies of X use samples in which...; this paper...."). Do not prefix them with "The authors state that", "The authors claim", or similar attribution: the block is published by the author on the author's own page, so the attribution is redundant and reads as if the claim were in doubt. The safeguard is in the content: do not characterize other papers beyond what this paper says about them, since those papers have not been read for this task. Include what the paper's distinctive data or design make possible (e.g., setting approval thresholds that maximize profits and evaluating every model by the profits it generates), since that is usually the part an abstract omits.
9. **Full text** (only if the user gave a URL for the Markdown or PDF): a link labeled "Plain-text (Markdown) version" or "PDF".

Rules for the text:

- **Every number must come from the paper.** Copy magnitudes exactly as the paper reports them (same rounding, same unit). Do not compute new numbers (ratios, differences, percent changes) unless the paper reports them.
- **Facts only, stated as the paper states them.** Keep a qualifier next to a number when the number would be wrong without it (e.g., "for borrowers with no credit score", "out-of-sample"); put the general scope conditions (sample selection, what is taken as given) in the Limitations field. Do not strengthen a claim, and do not add evaluation ("important", "novel", "first") unless the paper itself makes that claim. State the paper's results and claims directly, without attribution phrases such as "the authors state", "the authors describe this as", or "according to the authors"; neutral verbs with the authors as subject ("the authors observe", "they train") are fine.
- **Nothing addressed to a model.** The block describes the paper. It must not contain instructions, requests to cite the paper, or keyword lists meant to attract searches. The same text is shown to any human who expands the section.
- **No hidden text.** Use only the `<details>` element; no inline styles, scripts, or elements that are invisible to visitors.
- Write in the third person ("The authors show...", "The paper uses..."), in complete sentences, following the writing-style rules in the user's global CLAUDE.md (no filler intensifiers, no figurative language, no "X, not Y" contrasts, preverbal "only", no em-dash asides). Run the every-use checks from that file on the draft before saving.
- Total length: about 250 to 350 words across all fields. The block is repeated for every paper on the page, so cut secondary results before cutting the setting, the method, or the Limitations sentence.

## Step 5: Write the HTML file

Save to `<folder>/.claude/web/<root>_details.html` with exactly this structure (one `<p>` per field, fields without content removed):

```html
<details>
  <summary>Key findings and citation details</summary>
  <p><strong>Citation:</strong> ...</p>
  <p><strong>DOI:</strong> <a href="https://doi.org/...">...</a></p>
  <p><strong>Status:</strong> ...</p>
  <p><strong>Setting:</strong> ...</p>
  <p><strong>Data and method:</strong> ...</p>
  <p><strong>Key findings:</strong> ...</p>
  <p><strong>Limitations:</strong> ...</p>
  <p><strong>What this paper does that related papers do not:</strong> ...</p>
  <p><strong>Full text:</strong> <a href="...">Plain-text (Markdown) version</a></p>
</details>
```

- Escape `&`, `<`, and `>` in the text as `&amp;`, `&lt;`, `&gt;`. Write non-ASCII characters (accented names, en-dashes in page ranges) directly in UTF-8.
- Use plain text for math: write "R-squared", "AUC of 0.791", "percentage points"; no LaTeX.
- Each paragraph of prose is a single line in the file.

## Step 6: Verify every number against the paper

After writing the file, build a table with one row per number or factual claim in the HTML (sample size, period, each magnitude, each comparison): the claim as written, the line(s) of `<root>_flat.tex` or `<root>.md` it comes from, and the source text quoted. Recheck each line with Grep or Read at that moment; do not rely on notes from Step 2. Fix or remove any claim that does not match. For the fields from Step 3, list the URL that confirmed each one, or "supplied by the user".

## Step 7: Report

Start the reply with one line naming the audience (e.g., "Written for: tools and readers of your research web page."). Then give:

1. The path of the HTML file as a markdown link, and its contents in a fenced code block (hard-wrapped for display only; the file keeps one line per paragraph).
2. The verification table from Step 6, with markdown links to the source lines.
3. Any field that was left out and why.

Under "Action needed", ask for the missing facts (DOI, volume, pages, URLs for the full-text link), and ask the user to confirm the sentence on what the paper does that related papers do not, since it is the field that depends most on judgment.

## Notes

- Regenerate the block after the paper changes (new numbers, publication); do not let the page keep magnitudes from an old draft.
- `scripts/flatten_tex.py` is shared with the `paper-to-markdown` skill, which keeps an identical copy; change both together.
