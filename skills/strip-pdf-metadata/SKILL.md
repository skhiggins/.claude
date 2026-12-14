---
name: strip-pdf-metadata
description: Remove all document metadata (author, creator, producer, dates, XMP packet) from one or more PDFs so that it cannot be recovered, overwriting each PDF in place. Clears the metadata with exiftool (or PyMuPDF) and then rewrites the file with qpdf, because exiftool alone leaves the old metadata in the file's bytes; verifies that the name no longer occurs anywhere in the file and that the pages and text are unchanged. Use when the user calls /strip-pdf-metadata, or asks to strip, remove, scrub, or anonymize the metadata of a PDF (for example a referee report or a letter exported from Word), or asks to check whether a PDF's metadata was removed.
argument-hint: [path/to/file.pdf ...]
---

# Strip the metadata of a PDF

Goal: after this skill runs, each PDF has no Info entries and no XMP packet, and the old metadata is gone from the file's bytes, with the pages and text unchanged. The PDF is overwritten in place under its own name.

Why two tools are needed: `exiftool -all=` removes PDF metadata by appending an update to the end of the file. PDF readers then show no metadata, but the old values (for example the author's name) are still in the file and can be recovered with `exiftool -PDF-update:all=` or found by opening the file in a text editor. Rewriting the file with `qpdf --linearize` produces a new file that contains only the objects still in use, which drops the old metadata.

## Step 1: Determine the PDFs

Priority:

1. The skill arguments, if given. Each may arrive as an IDE @-mention (`@comments.pdf`); strip a leading `@`. A relative path is relative to the working directory. Several files may be given.
2. Otherwise, PDFs the user named in the conversation (for example "the comments and the letter").
3. Otherwise, ask the user which files to strip (AskUserQuestion with the `.pdf` files in the working directory as options). Do not guess, and never strip every PDF in a folder without being asked: papers and referee packets from other people should keep their metadata.

Each file must exist and end in `.pdf`. If the user asked only whether the metadata was removed, go to Step 3 and run the script with `--check`, which changes nothing.

## Step 2: Check that the PDF is newer than its source

If a Word file with the same base name sits next to the PDF (`comments.docx` next to `comments.pdf`), compare modification times. If the Word file is newer than the PDF, tell the user that the PDF predates the latest edits and ask whether to continue; stripping an out-of-date PDF is usually a mistake. If `~$` lock files show the Word file is open, say that unsaved edits cannot be seen.

## Step 3: Run the script

```
python <path-to-this-skill>/scripts/strip_pdf_metadata.py "<file1>.pdf" "<file2>.pdf"
```

Add `--also-search "<text>"` (repeatable) for any string that must not remain in the file but may not be in the metadata, for example the user's name when the Author field holds something else. The script always searches for the old metadata values, each word of the old Author value, and the operating-system user name. Do not write the user's name into this skill or into any file under version control; pass it on the command line only.

To inspect without changing anything:

```
python <path-to-this-skill>/scripts/strip_pdf_metadata.py --check "<file>.pdf" --also-search "<text>"
```

What the script does for each PDF:

1. Copies it to a temporary folder.
2. Clears the Info dictionary and the XMP packet on the copy, with exiftool if it is found and with PyMuPDF otherwise (`--metadata-tool exiftool|pymupdf` forces one).
3. Rewrites the copy with `qpdf --linearize`.
4. Verifies the rewritten copy: no Info entries, no XMP packet, the same page count, the same extracted text, and no occurrence of the search strings in the raw bytes or in the inflated streams (as UTF-8, Latin-1, UTF-16, or hex).
5. Overwrites the original only if the first four checks in item 4 pass. If any of them fails, the original is left untouched and the line starts with `FAILED`.

It finds qpdf on `PATH`, then in the `QPDF` environment variable, then under `C:\Dropbox\Programs\qpdf*\bin\`. It needs PyMuPDF or pypdf for the verification (`pip install pymupdf`).

The script never creates backup files next to the PDF, and it does not delete anything.

## Step 4: Report

Read the script's output and tell the user, for each file:

- `RESULT: clean`: say that the metadata is removed and what was removed (the `removed:` line), and that the pages and text are unchanged.
- `WARNING '<text>' still occurs ...`: the metadata dictionaries are gone but the string is still in the file. If the script says it is in the visible text, that is expected when the document itself contains the name (a signed letter), and the user should be told so. Otherwise the string is somewhere else, such as a PDF comment's author field, a bookmark, a form field, or an attachment; say that the file is not anonymous yet and that this skill does not remove those.
- `FAILED`: quote the reason. The original file was not changed.
- `NOTE backup file ...`: files such as `<name>.pdf_original` (left by an earlier exiftool run) still hold the old metadata, and may be an older version of the document. List them under "Action needed", tell the user not to upload them, and offer to delete them. Do not delete them without being asked.

## Limits

- The script removes document-level metadata. It does not remove names that are part of the content: visible text, PDF comments and their author fields, bookmarks, form fields, or embedded files. It reports them when they match a search string.
- The trailer's `/ID` entry (a pair of hashes) remains. It does not contain the author's name.
- An encrypted PDF that needs a password cannot be rewritten; the script reports the qpdf error and leaves the file unchanged.
- A PDF open in a program that locks it (Acrobat) cannot be overwritten; ask the user to close it and run the script again.
