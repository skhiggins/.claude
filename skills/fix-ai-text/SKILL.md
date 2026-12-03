---
name: fix-ai-text
description: Apply the replacements listed in the "To fix" section of the latest /check-for-ai-text report (.claude/ai_text_*.md) to the source files, using each row's verbatim Original → Fix substrings. Use when the user calls /fix-ai-text after reviewing an AI-wording report.
---

# Apply AI-wording fixes from the report

## Step 1: Locate and re-read the report

Reports live in the project's `.claude/` folder as `ai_text_{YYYYMMDD_HHMMSS}.md`. The same folder holds `ai_text_source_*.txt` and `ai_text_candidates_*.txt` from the check; those are not reports. Use the report passed as the skill argument if given; otherwise the `.md` file with the latest timestamp in its name. If the report is older than the last edit of the source files it lists, tell the user and confirm before applying.

**Always re-read the report now, even if you wrote it earlier in this session**: the user may have deleted rows, moved rows between `## To fix` and `## Unsure`, or edited a `Fix`. Act only on the current contents. Rows under `## Unsure` are not applied unless the user moved them into `## To fix`. A row moved from `## Unsure` may still have its replacement under a `Suggested` header or in the `Suggested` position; treat that cell as the `Fix`. If the moved row's replacement cell describes options in words and is not a verbatim replacement, do not guess: skip the row and ask the user which text to use.

## Step 2: Apply each fix

For every row in `## To fix` (paths relative to the project root), in document order:

1. **Generated files**: if the file is script-produced (anything under `results/`, or other generated tables, notes, or numbers), do NOT edit it. The change belongs in the generating script. Collect these to report.
2. Read the target file around the listed line (the `Line` cell is usually a markdown link such as `[123](../main.tex#L123)`; the number is the line). Line numbers may have shifted since the report was written: if `Original` is not on that line, search nearby lines and then the whole file, and use the listed line as the anchor to choose among several occurrences.
3. Take `Original` and `Fix` from the row with the code-span backticks removed and every `\|` converted back to `|` when Notes says "contains an escaped pipe".
4. Before editing, compare the two strings: the replacement must leave braces, `$`, and LaTeX quote marks balanced in the same way as the original, and it must keep every number, `\input`, citation key, and `\ref` that the original has. If it does not, skip the row and report it; the user edited the cell or the report has an error.
5. Apply the edit with the Edit tool: `old_string` = `Original`, `new_string` = `Fix`. If `Original` matches more than once in the file, extend both strings with adjacent text from the source line until `old_string` is unique; never use replace-all.
6. If `Original` cannot be found, the sentence was probably edited by hand or by an earlier row on the same sentence. Skip the row and note it; do not rewrite the current text from memory of what the row intended.
7. Change only the listed occurrence. Other occurrences of the same construction are separate rows.
8. **If an Edit call fails for any reason, stop immediately**: do not retry; show the user the intended change (file, old text, new text) and let them make it.

Write each paragraph as it is in the file: do not add line breaks inside a replacement, and do not reflow neighboring text.

Text inside a `%<*tag>`…`%</tag>` region that another document pulls in (`\quotepaper`/`\quotenotes`) is changed in the source document only; do not hand-edit the pulling document. Hand-duplicated text has its own row per file in the report; apply each.

Check the project's memory for conventions on edits to particular files before applying (for example, a file owned by a coauthor in which each substantive edit gets an inline note addressed to that coauthor). Follow them for these edits too.

## Step 3: Update the report

Edit the report: delete the rows that were applied, and annotate the rows that remain in `## To fix` (Notes column: "not found; already changed?", "generated file; fix in script", "replacement drops a number or unbalances braces; not applied") so that the report shows only what is outstanding. Leave `## Unsure` and the other sections untouched.

## Step 4: Report back

Summarize: the changes applied (with file:line links), the rows skipped and why, and the generated-file findings that need script changes. These edits change sentences, so recommend recompiling with the full pdflatex/biber/pdflatex sequence; for documents that pull tagged regions from another document, compile the source document first. If a response document quotes the edited paper text by hand, say that `/check-response-paper-text` will show what now differs. Suggest re-running `/check-for-ai-text` on the edited file to confirm the result.
