---
name: accept-edits
description: Accept tracked edits in LaTeX "track changes" markup, where each author wraps new text in a macro named after their initials that colors it (e.g., \sh{...}, \um{...}). Accepting removes the wrapper (the macro name and its matching closing brace) and keeps the text. Works on the text highlighted in the IDE and nowhere else in that file; when the highlighted text contains quote calls (\quotereply, \quotepaper, \quotenotes, \ExecuteMetaData), it also accepts the edits inside the tagged regions those calls pull, recursively and across files. Takes the initials to accept as the argument (e.g., /accept-edits um). Use when the user calls /accept-edits, or asks to accept, resolve, or clear an author's edits, track changes, or colored markup in a highlighted passage of a tex file.
---

# Accept tracked edits in highlighted text

The user and coauthors track changes in tex files by wrapping new text in a one-argument macro named after the author's initials, for example `\sh{new text}` or `\um{new text}`. The macro is defined in the preamble to print its argument in a color, e.g. `\newcommand{\um}[1]{\textcolor{orange}{#1}}`. The old wording is usually kept as a comment inside the wrapper:

```latex
We \um{%first quantify
   start by quantifying} the cost.
```

Accepting an edit means removing the wrapper and keeping its text, so the example becomes

```latex
We %first quantify
   start by quantifying the cost.
```

The commented-out old wording stays where it is. Wrappers of other authors stay too, including the user's own when the user asks to accept a coauthor's edits.

The scope is the text the user highlighted. Many passages in the response document are single-sourced: a call such as `\quotereply{tag}` or `\quotepaper{tag}` pulls a region marked `%<*tag> ... %</tag>` from the same file or from the paper. The highlighted call is only a pointer, and the edits the user sees in the PDF sit in the tagged region. For that reason the skill follows every quote call in the highlighted text and accepts the edits in the whole tagged region it pulls, then follows the quote calls inside that region, and so on.

A helper script next to this file, `accept_edits.py`, does the parsing and the editing. Use it for the edits; brace matching by hand is error-prone because old wording in comments often contains unbalanced braces.

## Step 1: Find the highlighted text

Take the selection from the `ide_selection` block of the message that called the skill: the file path, the line range, and the highlighted text.

If there is no selection, stop and ask the user to highlight the passage, unless the request names the scope another way (a line range, or tag names, which the script accepts through `--lines` or `--tags`).

## Step 2: Decide whose edits to accept

The argument lists the macros to accept, without the backslash: `/accept-edits um` accepts `\um{...}`, and `/accept-edits um sh` accepts both. A request in words ("accept my coauthor's edits, leave mine") names them the same way; map each person to the initials macro used in the file.

If no author is named, list what is in scope and ask the user which macros to accept:

```
python "<skill dir>/accept_edits.py" "<file.tex>" --lines A-B --list
```

Do not default to accepting everything. Revision markup such as `\new{...}` or `\added{...}` (text shown in color to referees) has the same form as an author's edits, and the user usually wants it kept.

Two conventions are built into the script:

- A macro named `NEW<initials>` or `<initials>NEW` (any letter case) that is defined as a one-argument wrapper counts as the same author (e.g., a paper may use `\NEWum` to mark the current-round edits of the author whose macro is `\um`). The output names every variant it included; `--no-variants` turns this off.
- The named macro is accepted under that name in every file reached, even where the macro is defined to print in black (an edit from an earlier round).

## Step 3: Dry run

1. Save the highlighted text, exactly as given in the `ide_selection` block, to a file in the session scratchpad with the Write tool. Do not create it with `echo` or a shell heredoc, since the shell can alter backslashes. If the selection text is truncated in the context or covers whole lines, skip this file and pass only `--lines`.
2. Run the script without `--apply`:

```
python "<skill dir>/accept_edits.py" "<file.tex>" --lines A-B --selection-file "<scratchpad>/selection.txt" --macro um [--macro sh] --diff
```

The selection file narrows the scope to the exact highlighted characters, which matters when the highlight starts or ends in the middle of a line. If the text cannot be matched, the script says so and uses the whole lines.

If the file with the selection is input by another document, pass that document with `--root "<root.tex>"`, because the quote macros and the track-change macros are defined in the root document's preamble. The script reads a `% !TEX root = ...` line by itself.

3. Read the output:

- `SCOPE` lists the selection and every tagged region reached through quote calls, with file and line range.
- `ACCEPTED` lists each wrapper that will be removed. `whole` means the wrapper is removed; `part` means the selection covers part of the wrapper's text, so the wrapper is split and stays around the text outside the selection.
- `SKIPPED` lists wrappers left in place, with the reason.
- `OTHER TRACKED-EDIT MACROS IN SCOPE, LEFT UNTOUCHED` lists the remaining color macros in scope and how often each occurs.
- `NOTE` lines report variants included, quote calls whose tag or file was not found, and lines deleted because they held only wrapper syntax.

Stop and tell the user, without applying, in two cases: the output says `REFUSED` (the brace balance of a file would change, which means the parse went wrong), or the scope includes a script-generated file such as a results table, which must never be edited by hand.

## Step 4: Apply

Rerun the same command with `--apply`. The script rewrites each file that changes and prints `WROTE <path>` for it.

Leave the skipped wrappers alone unless the user asks for them:

- A wrapper whose text starts with `[` is treated as a note to coauthors (e.g., `\um{[REWORD THIS]}`). Accepting it would put the note into the document as text, so it needs the user's decision. `--include-notes` accepts these as well.
- A wrapper is left unchanged when the edge of the selection falls inside a nested `{...}` group, a comment, or a control sequence within it, because the wrapper cannot be split there. A selection that covers the whole wrapper resolves it.

## Step 5: Report

Tell the user, briefly:

1. How many wrappers were accepted, by macro, file, and region, with a link to each file and line range. Say explicitly when a file other than the one with the selection was edited (for example the paper, through `\quotepaper`).
2. Each skipped wrapper with its reason and a link to its line.
3. Which other tracked-edit macros remain in the scope.
4. That nothing was compiled, unless the user asked for a compile.

## What the script handles

- Braces and macros inside `%` comments are ignored (`\%` is not a comment), so old wording kept in comments does not disturb the matching.
- Inside a tagged region reached through a quote call, every wrapper of the named macros is accepted. In the selection itself, a wrapper is accepted to the extent the selection covers its text.
- If the accepted text contains a declaration that lasts to the end of its group (`\itshape`, `\small`, `\color`, and similar), the braces are kept and only the macro name is removed, so the declaration does not affect the text that follows.
- If removing a brace would join a control word to the next letter (`\LaTeX\um{x}`) or let a control word swallow the following space (`\um{\LaTeX} is`), a space or `{}` is put in its place.
- A line that held only wrapper syntax (a lone `\um{` or `}`) is deleted, since an empty line would start a new paragraph and would put a blank line before a closing tag.
- For a tag defined more than once in a file, the first region is used, as in `catchfilebetweentags`.
- Macros defined to discard their argument (e.g., `\cut`) are never accepted, since accepting would delete the text.

## Practical notes

- Editing a tagged original changes every place that pulls it. That is the intended result: the tagged original is the single source of the text.
- The script does not delete commented-out old wording. If the user wants the comments removed as well, that is a separate request.
- After accepting edits in a region that is quoted elsewhere, `/check-response-paper-text` and `/check-response-quotes` remain the tools for checking that quotes still match and resolve.
