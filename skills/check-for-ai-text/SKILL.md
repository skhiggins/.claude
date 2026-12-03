---
name: check-for-ai-text
description: Read the full text of a LaTeX file (the one open in the IDE, or the path passed as the argument) plus every tex file it \input/\includes recursively, and write a timestamped markdown report of wording that reads as AI-written, using the "Writing style" rules in the user's global CLAUDE.md as the list of constructions to check (filler intensifiers, figurative language about what words or sentences do, "X, not Y" and "rather than" contrasts, postposed "alone", "[verb] no [noun]", post-verbal "only", inanimate subjects with agentive verbs, mystery-novel framing, sentence fragments, em-dash misuse, and the rest). Also works on a .md or .txt file. Reports only; never edits. Use when the user calls /check-for-ai-text or asks to check a document for AI wording, AI tics, or AI-sounding text. The companion /fix-ai-text applies the report.
---

# Check a document for AI wording

This is a full read-through by Claude, supported by a pattern script. It flags constructions that the user's writing rules list as typical of AI-written text, wherever they came from (the user, a coauthor, an RA, or an earlier Claude edit), and proposes a replacement for each. It reports; it never edits. The companion `/fix-ai-text` applies the report after the user has reviewed it.

The skill does not judge who wrote a passage, and it does not restyle prose. A sentence that breaks none of the rules is left alone, even if you would write it differently.

## Step 1: Determine the root file and the scope

Priority order for the root file:
1. A path passed as the skill argument (`.tex`, `.md`, or `.txt`).
2. The file currently open in the IDE (`ide_opened_file` context).
3. Otherwise, ask the user which file to check.

The root need not be the document's main file: if the open file is itself an `\input` section or appendix file, check it and whatever it inputs. Say in the report which file was the root.

If the argument also names sections, labels, exhibits, or line ranges (or the user asks for the IDE selection to be checked), restrict the findings to those spans, extended to whole sentences. Otherwise the scope is the whole root file and everything it inputs.

## Step 2: Read the rules

The rules are the section `## Writing style (responses and documents)` of the user's global CLAUDE.md (`~/.claude/CLAUDE.md`; on Windows `C:\Users\<user>\.claude\CLAUDE.md`). Find the heading with Grep and read the section in full, from that heading to the next `## ` heading, every time the skill runs, even if the file is already in your context: the user edits these rules.

That section is the authority. The catalog in Step 5 is an index of it with detection notes.
- If CLAUDE.md has a writing-style rule about wording or sentence construction that the catalog does not list, check for it as well, and label its rows with a short name taken from the rule's heading.
- If the catalog and CLAUDE.md disagree, follow CLAUDE.md.
- In either case, say in the report header and in the reply to the user that the skill's catalog is out of date, and name the rule.

Rules in that section about how replies to the user are formatted (hard-wrapping code blocks, not calling a response "final") are outside this skill. So are the LaTeX mechanics in the `## LaTeX` section (footnote placement, `\citet`/`\citep`, display math).

Also read the project's memory index (`MEMORY.md`) and any memory files about settled prose, terminology, or wording decisions. A sentence whose wording the user has already settled is not flagged; if it conflicts with a rule, mention it once under `## Settled wording not flagged` in the report.

## Step 3: Collect the text and the candidates

For a `.tex` root, run the collector shared with `/check-for-typos` from the skills directory (never a temp copy), with an explicit output name so that the file is not mistaken for a typo run:

```
python <skills-root>/check-for-typos/scripts/collect_tex.py "<root>.tex" --project-root "<project root>" --out "<project root>/.claude/ai_text_source_<YYYYMMDD_HHMMSS>.txt"
```

It expands every `\input`/`\include`/`\subfile` in document order, strips comment text (the `%` that starts each comment is kept), drops the argument of macros that the document defines as empty (`--drop-macros`, default `cut,cutrr`), skips script-generated includes under `results/`, `tables/`, `figures/`, `numbers/`, and prefixes every line `path:line:` with the original line number. Note its file list, line count, skipped generated files, and missing includes for the report.

Then run the candidate finder from this skill's directory:

```
python <path-to-this-skill>/scripts/find_ai_candidates.py "<project root>/.claude/ai_text_source_<timestamp>.txt" --project-root "<project root>"
```

For a `.md` or `.txt` root, skip the collector and run the finder on the file itself with `--raw`.

The finder writes `.claude/ai_text_candidates_<timestamp>.txt`: every pattern hit, grouped by rule (the group names are the rule names in Step 5), each as `path:line: [label] ...>>match<<...`. Read the whole candidates file. Every line in it is a candidate to be judged; it is not a finding. Some hits are tagged "likely literal"; the tag is a guess and does not settle the case.

## Step 4: Read the entire text

Read the collected file (or the raw file) with the Read tool in sequential chunks of at most 800 lines, from the first line to the last. Do not sample, skim, or stop early, and do not rely on the candidates file in place of reading: the rules below marked "read-through" cannot be found by pattern. For long documents, keep a checklist of chunks and append findings to a draft of the report after each chunk, so nothing is lost if the context is summarized.

Read the LaTeX as rendered prose: mentally drop markup wrappers (`\new{}`, `\added{}`, `\emph{}`, `\textbf{}`), treat `\citet`/`\citep`/`\ref` as names and numbers, and read math only for the prose around it.

While reading, do two things:
1. Dispose of every candidate from Step 3 on the lines you are reading: report it, or dismiss it as an allowed use.
2. Apply the every-use checks that the rules require: look at each "only", each "not", each "alone", each "carry", each "speak to", and each "bear on", and look for the read-through rules in every sentence.

## Step 5: What to flag

Each rule below gives the name to put in the report's `Rule` column, what to flag, what is allowed, and the usual repair. The wording of CLAUDE.md governs; read its examples.

**`intensifier`**: "honest", "honestly", "genuine", "genuinely", and "real" used as filler ("a genuine concern", "one real exception", "real outcomes").
- Allowed: "genuine" when authenticity is the literal point (a genuine signature); "real" with literal meaning (real numbers, real interest rate, real estate, real versus simulated data).
- Repair: delete the word, or state the distinction that it gestured at ("a request, as opposed to a redundant one").

**`figurative`**: figurative language about what words, sentences, arguments, papers, or results do: "load-bearing", "does (some) work", "does the heavy lifting", "pays for itself", "pay for it" and "cost less" said of text or space, "earns its place", "moves the needle", "land" (figurative), "speak(s) to", "bear(s) on", "pin(s) down", "lean(s) on", "carry" with an abstract rhetorical object (a claim, concession, contrast, emphasis, point, weight), and vivid metaphor of the same kind.
- Allowed: dead metaphors that are ordinary in academic prose ("the paper builds on", "estimates fall", "downstream effects", "raises a question", "run a regression", "the table shows"); literal senses (carry out a plan, carry a citation over, bear a cost or a risk, a person speaks to another person, literal leaning or landing).
- Repair: the literal verb. A paper, result, data set, figure, or finding that "speaks to" or "bears on" a question "is evidence on", "addresses", or "would show whether". "Pins down" becomes "determines", "identifies", or "fixes". "Leans on" becomes "depends on". "Carries the claim" becomes "expresses" or "suffices".

**`tick`**: "sharper", "sharpest", "sharpen" as praise or as a goal for prose or results.
- Allowed: "sharp" in technical senses (a sharp regression discontinuity, a sharp bound).
- Repair: the literal property (more precise, clearer, more specific, stronger).
- The rule in CLAUDE.md is open-ended ("other common AI verbal ticks"). The finder's `tick-related` group lists words that are widely associated with AI text but are not named in CLAUDE.md (delve, tapestry, testament, underscore, pivotal, multifaceted, nuanced, landscape, foster, "worth noting", and similar). These go under `## Unsure` at most, with rule `tick-related`, and only when the word is filler in its sentence.

**`inanimate-agent`** (read-through): an inanimate subject with an agentive action verb: "these campaigns convert their open rate into", "the footnote accomplishes", "the paragraph manages to", "the design chooses", "beliefs suppress".
- Allowed: conventional academic usages ("the table shows", "the paper argues", "the results suggest/indicate", "the model predicts", "column 1 reports"); authors as subjects; a quantity or outcome with a change-of-state verb ("estimates fall", "adoption increases", "the coefficient rises"); economic agents (firms, banks, lenders, managers, consumers, sellers), who are actors.
- Repair: make people the subject, or use a neutral verb ("for these campaigns, the average click rate was just 1\%").

**`mystery`**: detective-story framing of evidence: "a first clue", "a hint that", "a telltale sign", "the culprit", "smoking gun", "the mystery deepens", "the story becomes clear".
- Allowed: "puzzle" in its standard economics use.
- Repair: state the fact or result directly.

**`agent-verb-gap`** (read-through): the agent of a verb separated from the verb by a long modifier, a parenthetical, or a list, so that the reader must hold one of them in suspense ("applicants who would be approved (X\%) ... by both models").
- Repair: repeat the verb, switch voice, or split the sentence.

**`not-just`**: "Not X. Just Y.", "Not X—just Y.", "Not X. Not Y. Just Z.", "Not X. Not Y. Not Z."

**`x-not-y`**: "X, not Y" as a contrast device, mid-sentence ("X, not Y, drives Z") or appended ("the friction is trust, not information"; "observed for all firms, not only survey respondents"). Check every "not" for this.
- Allowed: negation that is the content of the sentence ("we do not observe rejected offers"; "the bank conditions on characteristics but not on the consumer's type" when both halves are substantive statements about the object described).
- Repair: state the affirmative claim on its own; if the contrast matters, put the negation in its own clause or sentence.
- Related forms that CLAUDE.md does not list ("it is not X but Y", "it is not X; it is Y") go under `## Unsure` at most, with rule `x-not-y-related`.

**`rather-than`**: "X rather than Y", "X instead of Y", or "as opposed to" used to assert a claim by contrast with a strawman or with the obvious alternative ("a description rather than a causal effect", "chosen rather than estimated").
- Allowed: the contrast is the literal content ("administered by phone rather than in person"; a counterfactual action that the model or the design compares).
- Repair: say what X is; if Y matters, state it as a separate claim. If the document has many "rather than" clauses, say so under `## Recurring patterns` even when individual uses are allowed.

**`alone`**: "[noun] alone" meaning "only [noun]" ("information alone", "whether trust alone could explain").
- Allowed: the literal sense (a manager who meets suppliers alone); "let alone"; "stand-alone".
- Repair: preverbal "only" or a restructured sentence ("firms that only receive information").

**`verb-no-noun`**: "[verb] no [noun]" ("firms form no new partnerships", "we find no effect").
- Repair: "do not [verb] [noun]" or "do not [verb] any [noun]".
- With a lexical verb, as in the rule's example, this goes under `## To fix`. Existential and possessive forms ("there is no effect", "has no effect") go under `## Unsure`: the rule's example does not cover them, and the user decides.

**`only`**: "only" placed after the verb when preverbal "only" is unambiguous ("update their beliefs only after transacting", "rises only slightly", "have only 7.4\% higher"). Check every "only".
- Allowed: the adjacent placement when preverbal "only" would leave a live ambiguity between two candidate restricted elements ("we surveyed only firms in the treatment group"); "not only ... but also"; "only" inside a noun phrase where no verb is involved ("the only bank").
- Repair: move "only" before the verb. If you cannot tell which element is restricted, put the row under `## Unsure`.

**`fragment`** (read-through): a sentence of prose without a subject and a finite verb ("The result: chaos.", "Not ideal.", "In particular, the code that built X and Y.", a noun phrase standing alone for emphasis).
- Allowed: headings, labels, table cells, captions' title lines, and list items that are short items.
- Repair: complete the sentence or attach the fragment to its neighbor.

**`future-present`** (read-through): a future event described in the present tense ("treatment continues until we reach 9,600 stores").
- Allowed: timeless statements about a model, a procedure, or a document ("Section 5 presents").
- Repair: the future tense. If you cannot tell from the document whether the event has happened, put the row under `## Unsure`.

**`em-dash`**: an em-dash (`---` in LaTeX, `—` elsewhere) in one of the uses that the rule lists: "not X—just Y"; a vague logical connective ("The tests failed—the config was stale"); false drama around a mild parenthetical that commas would handle; a dash followed by a fragment as a punchline; a dash where a colon belongs, i.e., an expected amplification or a list; a dash in a heading or after a bold label; more than one dash-pair in a sentence or a paragraph cut into repeated dash-asides; spaces around the dash.
- Allowed: a single dash or dash-pair per sentence that marks an unexpected amplification or an aside containing commas, set with no spaces. LaTeX `--` in number ranges is an en-dash and is not covered.
- Repair: commas, a colon, parentheses, or two sentences. Judge every em-dash the finder lists; in a long paper most will be allowed, and the report should list the ones that are not.

## Step 6: Classify each finding

**To fix**: the instance falls under a rule as CLAUDE.md states it, is none of the rule's allowed uses, and has a replacement that keeps the meaning.

**Unsure**: list separately, with a one-line reason:
- the use may be the literal or conventional one that the rule allows;
- the repair depends on something the document does not say (which element "only" restricts, whether an event is still in the future, what a "real" was meant to distinguish);
- the construction is a relative of a listed one (`tick-related`, `x-not-y-related`, existential "no");
- a rewrite would need to move or change material on other lines, or the sentence is one the authors may have worded deliberately (a title, an abstract sentence, a proposition statement).

**Do not flag:**
- allowed uses named in the rules;
- direct quotations, survey and treatment wording shown to participants, translated quotations, and titles of cited works;
- text in script-generated files (never propose editing these; if a generated note or caption has a flagged construction, list it under `## Unsure` with "fix in generating script");
- math, code, file paths, `\label`/`\ref` keys, bib keys, URLs;
- commented-out text (the collector strips it);
- wording the user has settled (project memory);
- anything that is a matter of taste and falls under none of the rules.

## Step 7: Write the replacements

- Keep the author's meaning, numbers, citations, cross-references, and LaTeX intact (braces, `\%`, `~`, `\input` numbers, math). Change the flagged construction and what the grammar then requires, and nothing else.
- A replacement must itself pass every rule in Step 5. Removing "X, not Y" by writing "X rather than Y", or removing a dash by adding a fragment, is not a repair.
- Match the document's register and its conventions (first-person plural, tense for results, the paper's terms for its objects).
- When a sentence contains several flagged constructions, write one row for the sentence with one combined replacement, and list all the rules in the `Rule` cell. Two rows whose `Original` spans overlap cannot both be applied.
- If no replacement keeps the meaning, or the right one depends on the author's intent, put the row under `## Unsure` and describe the options in the last column.

## Step 8: Write the report

Write `.claude/ai_text_{YYYYMMDD_HHMMSS}.md` in the project's `.claude/` folder (timestamp of the run, never overwrite). Use exactly this structure (`/fix-ai-text` parses it, and the user may delete rows, move rows between sections, or edit a `Fix` before running it):

```markdown
# AI-wording report

- Root file: paper/main.tex
- Scope: whole document (or the sections / line ranges checked)
- Date: YYYY-MM-DD
- Rules: ~/.claude/CLAUDE.md, "Writing style (responses and documents)", as read on YYYY-MM-DD (note here any rule that the skill's catalog lacks)
- Files read: N (list)
- Skipped as generated: (list, or none)
- Includes not found: (list, or none)
- Candidates from the pattern script: N listed, M reported, the rest dismissed as allowed uses

## To fix

| File | Line | Rule | Original | Fix | Notes |
|---|---|---|---|---|---|
| paper/main.tex | [412](../paper/main.tex#L412) | figurative | `pins down the markup` | `determines the markup` | |
| paper/main.tex | [530](../paper/main.tex#L530) | x-not-y | `The binding constraint is trust, not information.` | `The binding constraint is trust. Information is not the constraint.` | drop the second sentence if the contrast is not needed |

## Unsure

| File | Line | Rule | Original | Suggested | Why unsure |
|---|---|---|---|---|---|
| paper/main.tex | [601](../paper/main.tex#L601) | verb-no-noun | `there is no treatment effect` | `there is not a treatment effect` | existential "no"; the rule's example is a lexical verb |

## Settled wording not flagged

- [paper/main.tex:76](../paper/main.tex#L76): "..." (settled on YYYY-MM-DD per project memory; would otherwise fall under `only`).

## Recurring patterns

- `rather-than`: 9 uses in the document, 3 reported.
- `em-dash`: 59 em-dashes, 6 reported (4 with two dash-pairs in one sentence).
```

- `Line` is a markdown link relative to the report file, so the user can click to the line: a source file at the project root is `../main.tex#L123`, one in `paper/` is `../paper/main.tex#L123`. Link every line number mentioned in Notes the same way. Keep `File` as plain text.
- `Rule` holds the rule names from Step 5, comma-separated when a row covers several.
- `Original` is a **verbatim substring of one source line**, in backticks, unique on that line, and it includes every character that the replacement changes. For a word swap, quote the phrase with a few words of context. For a restructured sentence, quote the whole sentence or clause, so the user can read the replacement in full. `Fix` (or `Suggested`) replaces exactly that substring. `/fix-ai-text` applies `Original` → `Fix` with an exact-match edit, so both must be copyable as they are.
- A row cannot span a line break. If a sentence runs over several source lines, give one row per line, or put the row under `## Unsure` and describe the change.
- Choose spans without a `|` character where possible, since `|` ends a table cell. If the span must contain one, write it as `\|` and say "contains an escaped pipe" in Notes; `/fix-ai-text` converts it back.
- One row per sentence; sort rows by file (document order) and then by line.
- If the flagged text sits inside a `%<*tag>`…`%</tag>` region that another document pulls in (`\quotepaper`/`\quotenotes`), note "shared tagged region; edit here only". If the same text is hand-duplicated in another document, add a row for the other file.
- `## Recurring patterns` gives, for each rule with more than a couple of instances, the number of candidates and the number reported. Omit `## Settled wording not flagged` and `## Recurring patterns` when they would be empty.

Before finishing, check the replacements with the finder:

```
python <path-to-this-skill>/scripts/find_ai_candidates.py --check-report "<project root>/.claude/ai_text_<timestamp>.md"
```

It lists listed constructions that appear in the `Fix` and `Suggested` cells. Judge each hit (a preverbal "only" or a literal use is fine) and rewrite any replacement that breaks a rule. Then reread each `Fix` once as a sentence in its paragraph, for a finite verb, for agreement, and for balanced braces and `$`.

## Step 9: Report back

Tell the user: the report filename (as a link), the scope checked, the counts for To fix and Unsure by rule, the recurring patterns in one or two lines, files skipped as generated, includes not found, and any rule in CLAUDE.md that the catalog lacks. Say that they can edit the report (delete rows, move Unsure rows into To fix, change a Fix) and then run `/fix-ai-text` to apply it. Do not apply any change yourself, and do not delete the source and candidates files in `.claude/`; they are the record of what was checked.
