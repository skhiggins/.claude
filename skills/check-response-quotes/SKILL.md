---
name: check-response-quotes
description: Check that every catchfilebetweentags quote call in the referee-response document (\quotepaper, \quotenotes, \quotereply, raw \ExecuteMetaData, and any other wrapper macro defined around it) pulls a tag that exists and is well formed in its target file. A misspelled tag makes the call print nothing with no error in the LaTeX log, so the quoted passage silently disappears from the PDF. Writes a dated markdown report to the project's .claude folder. Use when the user calls /check-response-quotes or asks whether the quote tags, paper quotes, or tag pulls in the response document all resolve.
---

# Quote-tag audit for the response document

The response document quotes the paper, exhibit notes, and its own earlier replies through `catchfilebetweentags`: a region is marked in the source file with `%<*tag>` and `%</tag>`, and a call such as `\quotepaper{tag}`, `\quotenotes{file}{tag}`, or `\quotereply{tag}` pulls it in. The package fails silently when the tag does not exist. The call prints nothing, the log shows no error, and the document compiles. A typo in a tag name (for example a trailing period, `\quotepaper{mech-third-organizational.}`) therefore removes a quoted passage from the PDF without any warning. This skill finds those calls.

This skill checks that each pull resolves. It does not check that the pulled text is the right text; `/check-response-paper-text` covers the content of quoted passages and exhibits.

## Step 1: Choose the document

Use the tex file passed as the argument. If there is no argument, use the file open in the IDE when it loads `catchfilebetweentags`. Otherwise use the project's response document (in this project, `paper/RR_Response_ECMA/r_BehavioralFirmsProfitableOpportunities.tex`). If several files are plausible, ask the user which one to check.

## Step 2: Run the checker

The helper script lives next to this file. Run it with the document path and the project's `.claude` folder as the report directory:

```
python "<skill dir>/check_quote_tags.py" "<document.tex>" --report-dir "<project root>/.claude"
```

Pass `--report-dir` explicitly. A subfolder of the project can contain its own `.claude` folder, and the report belongs in the project root's `.claude`.

The script exits with code 1 when it finds errors, which is expected behavior and does not mean the script failed. It writes `response_quotes_YYYY-MM-DD.md` and overwrites a report from the same day.

What the script does:

1. It reads the macro definitions in the document and detects every wrapper defined around `\ExecuteMetaData`, including an optional-argument default file (as in `\quotepaper`) and `\jobname.tex` (as in `\quotereply`, which pulls from the document itself). New wrapper macros are picked up automatically.
2. It finds every live call to those macros and to `\ExecuteMetaData`. Calls in commented-out text are skipped because they are not compiled. It reads the document and, recursively, every tex file in the document's folder tree that the document reads with `\input` or `\include` (for example `replies/reply_1_2.tex`, where parts of the response document are kept in their own files). Files outside that folder tree, such as results tables, are not scanned for calls.
3. For each call it resolves the target file relative to the document's folder and checks the tag there.

Errors, each of which makes the call print nothing or break:

- The tag is not defined in the target file. The report lists the closest existing tag names, which usually identifies the typo.
- The target file does not exist.
- The tag is opened and never closed, or it closes before it opens.
- A `\quotereply` call sits inside its own tagged region, which recurses without end.

Warnings:

- The tag is defined more than once in the target file. The package uses the first region.
- The tagged region contains no text.

The report also lists tags that are defined in the document itself and never pulled from it. These are harmless and are shown for cleanup.

## Step 3: Verify and report to the user

1. Read the report.
2. For each error, open the call and the target file and confirm the diagnosis. For a missing tag, read the region under the suggested closest tag and judge from the surrounding reply text whether that region is the passage the call was meant to quote.
3. Summarize in the dialog: the number of calls checked, each error with a link to the call line, and the proposed correction for each. Link the report file.

Do not edit any file as part of this skill. If the user asks for the fixes, change the tag name in the call (or add the missing closing tag in the source file) and then rerun the checker and recompile the document to confirm.

## Practical notes

- A clean run only shows that the tags resolve. After adding or renaming a quote call, a look at the compiled PDF remains the way to confirm that the intended passage appears.
- Tags are matched exactly, including case, spaces, and punctuation.
- The paper is the source of truth for `\quotepaper` and `\quotenotes` text, and the tagged original in the response document is the source of truth for `\quotereply` text. Never fix a failed pull by pasting the text into the response document.
