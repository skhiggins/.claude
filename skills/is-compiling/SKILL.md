---
name: is-compiling
description: Check whether a LaTeX document is being compiled right now, on this machine or on a coauthor's machine whose build files arrive through file sync (e.g., Dropbox) — using running TeX processes, '(busy)' markers, an incomplete .log, build files growing during a short watch, and a write-locked PDF. Takes an optional tex file as the argument; with none, checks every root document found under the working directory. Use when the user calls /is-compiling or asks whether a document is compiling, whether it is safe to compile now, or why build files are changing. Companion to /is-someone-editing, which answers who last edited or compiled.
---

# Is the document compiling right now?

Two machines compiling the same synced document at once clobber each other's build files (`.aux`, `.log`, `.bbl`, `.synctex.gz`), which produces truncated `.aux` files, wrong-format `.bbl`s, corrupted PDFs, and broken `\externaldocument` references. Before starting a compile — mine or the user's — this skill answers whether one is already running.

This is the **generic, cross-project version** of the skill. If the current project has its own copy under `<project>/.claude/skills/is-compiling/`, use that copy instead: it knows the project's documents and machine fingerprints.

The deliverable is a short answer in chat: compiling now (and where) / not compiling / leftovers of an interrupted compile, with the evidence. Never start a compile as part of this skill.

## Step 1: Run the evidence script

```
python "<skill dir>/check_compiling.py" [TEXFILE ...] [--root DIR]
```

With no arguments it checks every root document (a `.tex` containing `\documentclass`, excluding archive folders and conflicted copies) found up to two levels below the working directory, newest first, up to six. Pass the tex file's path when the user asks about one document. `--watch-sec S` sets the growth-watch window (default 4 seconds; 0 skips the wait).

For each document the script prints: `(busy)` markers for that jobname; the modification times of the source and every build artifact; whether the `.log` is FINISHED or INCOMPLETE and its machine-identifying first line; which files changed size during the watch window; whether the PDF is write-locked; and a verdict. Before the per-document checks it lists the TeX processes running on this machine with their command lines.

## Step 2: Interpret the evidence

- **A TeX process on this machine** whose command line names the document means the compile is local — the user's editor (or I) started it. Wait for it to finish rather than starting another.
- **Files growing during the watch, with no local process**, means the compile is running on another machine and the sync service is streaming its output here. The same holds for a `(busy)` marker modified in the last few minutes: pdfTeX creates `<jobname>.synctex(busy)` while it runs and renames it away when it finishes, so a fresh one is a compile in progress. To say whose machine, use the `.log` first line (distribution, version, format-dump date) and the clock offset between the log's internal timestamp and the file time — see the fingerprint guidance in the is-someone-editing skill; a project-level copy of either skill may carry the project's fingerprint table.
- **An INCOMPLETE `.log`** (no "Output written on" / memory-usage block at the end) modified in the last ~5 minutes supports "running now". An old incomplete `.log` or a stale `(busy)` marker (hours or years old) means a compile was interrupted or crashed — then warn that the interruption may have left a truncated `.aux`, which breaks cross-references (and, in a paper/response-doc pair, every `\externaldocument` reference) until the document gets a full recompile (pdflatex → biber/bibtex → pdflatex).
- **A write-locked PDF** with no compile running usually means a viewer (e.g., Adobe Acrobat) holds the file. That will make the next compile fail with "I can't write on file ...pdf" and empty the `.aux` — tell the user to close the viewer first. SumatraPDF does not lock the file.
- **Sync lag caveat:** a compile that just started on another machine can be invisible here for some seconds, and its artifacts may arrive in waves (e.g., the `.log` after the `.pdf`). A clean result is therefore "no sign of a compile", never a guarantee. If the stakes are high (about to run a long full sequence), rerun the script once after a minute, or check with the coauthor.

Timestamps the script prints are this machine's local time; the time inside the `.log`'s first line is the compiling machine's clock, so a consistent difference marks a coauthor in another time zone.

## Step 3: Report

State the verdict first, per document ("The response doc is compiling right now on a MiKTeX machine — a coauthor's"; "Nothing is compiling; the last compile finished cleanly at 12:53 PM"). Then the evidence: process, busy markers, log status and first line, growth-watch results, PDF lock. If the user asked because they want to compile, say explicitly whether it is safe to start now and what to wait for or close first.

Also report, briefly, leftovers worth cleaning up or acting on even if not asked: an interrupted compile's incomplete `.log` (and the truncated-`.aux` risk), a locked PDF, a `.bbl-SAVE-ERROR` file (biber could not replace a locked `.bbl`), or a `.bbl` whose format version will break the next compile (old-biber format 3.2 — the fix is to rerun biber by hand).
