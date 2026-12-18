---
name: is-someone-editing
description: Determine whether a coauthor (or anyone else) is currently editing or compiling a project's LaTeX documents, using file-system evidence in the shared (e.g., Dropbox-synced) folder — recent save times, '(busy)' in-progress markers, conflicted copies, and compile-artifact headers (.log/.bbl/.blg) that identify which machine last compiled. Takes an optional author name or folder as the argument; with none, checks the project's tex folders. Use when the user calls /is-someone-editing or asks whether a coauthor is editing, whether it is safe to edit a file, or who last compiled a document.
---

# Is someone editing the project's documents?

Projects shared through Dropbox (or similar file sync) have no locking: two machines saving the same file at once silently overwrite each other, and a coauthor's stale editor buffer saved later can wipe out newer text. Before the user edits — or before I edit — they often ask whether a coauthor is editing right now. The sync service does not say who saved a file, but the file system holds enough evidence to answer with reasonable confidence.

This is the **generic, cross-project version** of the skill. If the current project has its own copy under `<project>/.claude/skills/is-someone-editing/`, use that copy instead: it carries the project's machine-fingerprint table (who runs which TeX distribution, in which time zone) and its folder layout.

The deliverable is a short assessment in chat: editing now / not editing / cannot tell, with the evidence. Never edit any file as part of this skill.

## Step 1: Run the evidence script

```
python "<skill dir>/check_editing.py" [FOLDER ...] [--root DIR]
```

The root defaults to the current working directory; with no folder arguments the script watches the root plus every subfolder (two levels deep) containing `.tex` files, newest first, up to 8. Pass the relevant folders explicitly when the project is large. `--recent-min M` changes what counts as a recent save (default 30 minutes).

The script prints, in order: the current time; the most recently modified files in each watched folder with their ages; `(busy)` in-progress markers anywhere under the root; sync-conflict copies (recent ones flagged); the machine-identifying headers of recent `.log`, `.bbl`, and `.blg` files in the watched folders; and the TeX processes running on this machine.

## Step 2: Interpret the evidence

The question has two parts: **is anyone active**, and if so, **is it the user's own machine or a coauthor's**.

**Is anyone active?**

- Source files (`.tex`) saved in the last ~30 minutes mean someone saved recently. Build artifacts (`.pdf`, `.synctex.gz`, `.aux`, `.log`, `.bbl`) with fresh times mean someone compiled.
- A `(busy)` marker (e.g., `*.synctex(busy)`) means a compile is running at this moment on some machine (pdfTeX renames it away when it finishes).
- A conflicted copy with today's date means two machines edited the same file at nearly the same time — report it prominently, since the user may have just lost edits.
- TeX processes in the local tasklist mean the compile is on this machine (the user's own activity, or mine).

**Whose machine?** Attribute recent compiles with the artifact headers:

- **Distribution and version in `.log` line 1**: e.g., `pdfTeX ... (TeX Live 2026) (preloaded format=pdflatex 2026.11.11)` vs. `... (MiKTeX 26.5) ...`. Different people rarely run identical distributions, versions, and format-dump dates, so this line separates machines even when it cannot name them. Build the project's fingerprint table by asking the user who runs what, or from compiles whose author is known (e.g., one the user just ran) — and record it in a project-level copy of this skill or in project memory for next time.
- **Clock offset**: the `.log`'s first line ends with the compile's wall-clock time on the compiling machine, while the file's modification time is in this machine's local time. A consistent offset (e.g., 2 hours earlier) identifies a coauthor in another time zone.
- **`.bbl` line 2 ("bbl format version X") and the `.blg` biber/BibTeX version**: an old biber (2.17/2.19) writes format 3.2, which also breaks the next compile on a machine with current biblatex; current biber (2.22+) writes 3.3. Same-version machines are indistinguishable on this signal — use the `.log` line and clock offset instead.
- These fingerprints go stale when anyone upgrades TeX. If a header contradicts what is on record, say so and reason from the header itself rather than forcing the old attribution — and update the record.

**Then separate the user's own trail from a coauthor's.** Saves and compiles made during this session (by the user in the IDE, or by me) explain themselves; check the session's own history before attributing a timestamp to a coauthor. A save time alone never identifies the writer — only a compile leaves machine fingerprints.

## Step 3: Report

State the conclusion first ("No sign that a coauthor is editing" / "Someone compiled the response doc 4 minutes ago on a MiKTeX machine — not one of the user's"), then the evidence: last save and compile times with ages, the machine attribution from the headers, and any busy markers or fresh conflicted copies.

Always include the standing caveat: file sync only shows **saved** files. A coauthor with the file open and unsaved changes is invisible until they save, and an old buffer saved later can overwrite newer text. So "no sign of editing" is not a guarantee; if the user is about to make substantial edits, suggest pinging the coauthor directly when the stakes are high.

Also report, briefly, anything anomalous the script surfaces even if not asked: missing build files where a fresh PDF exists (someone cleaned, or compiled with an output directory), a `.bbl-SAVE-ERROR` file (biber could not replace a locked `.bbl`), or a `.bbl` whose format version would break the next compile (format 3.2 — the fix is to rerun biber by hand).

Companion skill: `/is-compiling` answers the narrower question of whether a build is running at this moment.
