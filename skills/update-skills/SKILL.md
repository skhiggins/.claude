---
name: update-skills
description: Reconcile duplicated skills between the project's .claude/skills folder (Dropbox-synced across machines) and the user-level ~/.claude/skills folder (shared across projects on this machine). Finds skills present in both, diffs them, infers which copy is newer, asks the user to confirm, then copies the confirmed newer copy over the older one so both locations match. Skills present in only one location are copied to the other so every skill lives in both places. Use when the user runs /update-skills or asks to sync/reconcile their skills.
---

# Update duplicated skills

The user keeps user-created skills in two places on purpose:

- **Project-level**: `<project>/.claude/skills/<name>/` — travels across machines via Dropbox, but only applies to that project.
- **User-level**: `~/.claude/skills/<name>/` — applies to every project on this machine, but does not sync across machines.

Edits sometimes land in only one copy. This skill reconciles them.

## Step 0 — Pull the user-level repo first

`~/.claude` is a git repository (remote: github.com/skhiggins/.claude), and skill edits pushed from another machine reach this one only through git. Before any comparison, run `git -C ~/.claude fetch` and `git -C ~/.claude status -uno`. If the branch is behind and can fast-forward, pull; if it has diverged or the pull would touch locally modified skill files, stop and tell the user before comparing. Skipping this check risks treating a stale local copy as "newer" and propagating it over the project copy (flagged by the user 2026-12-17). The project-level copies have no git remote of their own — they travel via Dropbox — and a machine with unpushed or unsynced edits stays invisible to every check here; note that caveat in the report. At the end of the run, remind the user that the changes under `~/.claude/skills` are uncommitted until they commit and push.

## Step 1 — Enumerate and match

List skill directories (those containing a `SKILL.md`) under both locations. Match by directory name. Skills present in only one location are handled in Step 5b.

## Step 2 — Compare each matched pair

For each skill present in both locations, compare the full directory trees (every file, not just SKILL.md): same set of relative paths, and same content per file (e.g., `Get-FileHash -Algorithm SHA256`). If identical, report the skill as in sync and move on.

## Step 3 — For pairs that differ, infer which is more recent

Gather evidence, in rough order of reliability:

1. **File timestamps**: `LastWriteTime` of each differing file. `Copy-Item` and Dropbox both preserve modification times, so after a sync the two copies have equal mtimes; a strictly later mtime usually indicates a later manual edit. Be suspicious if timestamps and content evidence disagree.
2. **Content structure**: is one version a superset of the other (extra sections, extra files, extra rules)? Additions usually indicate the newer copy; but a deliberate trim is also possible, so treat this as suggestive, not decisive.
3. **Internal clues**: dates, references to tools/paths/features that only existed later, version notes.
4. **Git history**: if either location is inside a git repo, `git log` on the skill path is authoritative for that copy.

## Step 4 — Explain to the user, then confirm

In a standalone message with no tool calls attached, for each differing skill explain:

- **How the copies differ** — a concise, human-readable description of the substantive differences (not a raw dump unless the user asks).
- **Which copy you think is more recent and why**, citing the evidence from Step 3. If you have no view, say so, but still walk through the evidence you considered and why it was inconclusive.

Then ask the user to confirm which copy is most recent, using AskUserQuestion with **one question per duplicated skill** (never bundle multiple skills into one multi-select). Options per skill: project copy is newer / user copy is newer / skip this skill.

## Step 5 — Copy the confirmed newer copy over the other

For each confirmed skill, copy the newer skill directory over the older location so the two are identical (e.g., `Copy-Item -Recurse -Force <newer>\* <older>\`). If the older copy contains files that do not exist in the newer copy, do not silently delete them — tell the user which files would be removed and confirm before deleting.

## Step 5b — One-location skills

Do not assume a one-location skill needs copying; the location is usually deliberate (ruled by the user 2026-12-17):

- **User-only skills tracked by the `~/.claude` git repo** stay user-level: the repo is their cross-machine channel, and duplicating them into projects only creates reconciliation work. Check with `git -C ~/.claude ls-files skills/<name>`. Copy one into a project only when the user asks or the skill is specific to that project.
- **User-only skills ignored by `skills/.gitignore`** (as of 2026-12-17: the referee-workflow skills assess-report, assess-revision, check-letter, draft-comments, draft-summary, plus travel-guide) are deliberately kept out of the public repo. They have no git sync, so they exist only on this machine unless copied into a Dropbox-synced project (as travel-guide is). List them and ask the user whether any should be copied into the current project for cross-machine travel, noting that a shared project folder exposes them to coauthors. Never edit `skills/.gitignore` itself.
- **Project-only skills** should generally also exist at user level so other projects can use them: offer to copy each one, preserving modification times (`Copy-Item -Recurse`, or `cp -rp`). A project-specific skill (hard-coded paths, coauthor fingerprints) is better rewritten as a generic user-level version than copied as is — confirm with the user which treatment each gets.

## Step 5c — Refresh generated Codex skill stubs

If the project has `.agents/refresh-skills.ps1` (projects used with OpenAI Codex keep generated stubs in `.agents/skills/` that redirect Codex to the originals in `.claude/skills/`), run it with PowerShell at the end of any run that added or renamed a skill in the project's `.claude/skills` or changed a SKILL.md's frontmatter (`name` or `description`): `powershell -File <project>/.agents/refresh-skills.ps1`. It regenerates only its own marked stubs and throws if a SKILL.md lacks a matching `name:` or a single-line `description:` — report such an error rather than editing the stub by hand. Entries in `.agents/skills/` without the generated marker are Codex-only skills: leave them alone and do not treat them as out-of-sync copies.

## Step 6 — Report

Summarize: which skills were in sync, which were updated and in which direction, and which were copied to the other location (plus any the user chose to keep in one place), and whether the Codex stub refresh (Step 5c) ran.
