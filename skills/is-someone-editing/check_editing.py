#!/usr/bin/env python3
"""Gather file-system evidence on whether someone (the user or a coauthor) is
currently editing or compiling a project's tex documents. Generic version:
the project root is the current working directory (or --root), and the watched
folders are given as arguments or auto-discovered.

Prints facts only; the interpretation rules are in SKILL.md next to this file.

Usage:
    python check_editing.py [FOLDER ...] [--root DIR] [--top N] [--recent-min M]

With no FOLDER arguments it watches the root plus every subfolder (two levels
deep) that contains .tex files, ranked by most recent tex save, up to 8 folders.
"""
import argparse
import datetime as dt
import os
import subprocess

TEX_PROCESSES = ("pdflatex", "xelatex", "lualatex", "latexmk", "biber", "bibtex")
SKIP_DIRS = {".git", ".claude", ".vscode", ".texpadtmp", "archive", "old",
             "__pycache__", "node_modules"}


def age_str(mtime, now):
    delta = now - dt.datetime.fromtimestamp(mtime)
    mins = delta.total_seconds() / 60
    if mins < 90:
        return f"{mins:5.1f} min ago"
    hours = mins / 60
    if hours < 48:
        return f"{hours:5.1f} hr  ago"
    return f"{hours/24:5.1f} day ago"


def default_folders(root):
    """Root plus subfolders (depth <= 2) containing .tex files, newest first."""
    cands = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirnames[:] = [d for d in dirnames
                       if d.lower() not in SKIP_DIRS and depth < 2]
        texes = [f for f in filenames if f.lower().endswith(".tex")]
        if texes:
            newest = max(os.path.getmtime(os.path.join(dirpath, f)) for f in texes)
            cands[dirpath] = newest
    return [p for p, _ in sorted(cands.items(), key=lambda t: -t[1])[:8]]


def list_recent(folder, top, now):
    try:
        entries = [os.path.join(folder, f) for f in os.listdir(folder)]
    except OSError as e:
        print(f"  [cannot list {folder}: {e}]")
        return []
    files = [(p, os.path.getmtime(p)) for p in entries if os.path.isfile(p)]
    files.sort(key=lambda t: t[1], reverse=True)
    for p, m in files[:top]:
        stamp = dt.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M:%S")
        print(f"  {stamp}  ({age_str(m, now)})  {os.path.basename(p)}")
    return files


def scan_markers(root, now, recent_min):
    busy, conflicted = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git",)]
        for f in filenames:
            p = os.path.join(dirpath, f)
            low = f.lower()
            if "(busy)" in low or low.endswith(".partial"):
                busy.append(p)
            if "conflicted copy" in low:
                conflicted.append(p)
    print("\n== In-progress markers ('(busy)' etc.; a compile or sync is running NOW) ==")
    if busy:
        for p in busy:
            m = os.path.getmtime(p)
            stamp = dt.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")
            print(f"  {stamp}  ({age_str(m, now)})  {p}")
    else:
        print("  none")
    print("\n== Dropbox conflicted copies (recent ones mean two machines edited at once) ==")
    if conflicted:
        rows = sorted(((os.path.getmtime(p), p) for p in conflicted), reverse=True)
        shown = 0
        for m, p in rows:
            mins = (now - dt.datetime.fromtimestamp(m)).total_seconds() / 60
            flag = "  <-- RECENT" if mins <= recent_min * 48 else ""
            if shown < 8 or flag:
                stamp = dt.datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")
                print(f"  {stamp}  {os.path.relpath(p, root)}{flag}")
                shown += 1
        if len(rows) > shown:
            print(f"  ... and {len(rows) - shown} older ones")
    else:
        print("  none")


def head_lines(path, n):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return [ln.rstrip("\n") for ln in (fh.readline() for _ in range(n)) if ln]
    except OSError:
        return []


def forensics(folders, now, max_age_days):
    print(f"\n== Compile-artifact headers, last {max_age_days} days "
          "(identify WHICH machine compiled) ==")
    any_found = False
    skipped = 0
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for f in sorted(names):
            p = os.path.join(folder, f)
            if not os.path.isfile(p):
                continue
            ext = os.path.splitext(f)[1].lower()
            if ext not in (".log", ".bbl", ".blg"):
                continue
            if (now - dt.datetime.fromtimestamp(os.path.getmtime(p))).days > max_age_days:
                skipped += 1
                continue
            any_found = True
            stamp = dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime(
                "%Y-%m-%d %H:%M:%S")
            print(f"  {f}  (written {stamp}, {age_str(os.path.getmtime(p), now)})")
            if ext == ".log":
                for ln in head_lines(p, 2):
                    print(f"    | {ln}")
            elif ext == ".bbl":
                for ln in head_lines(p, 2):
                    if "format version" in ln or "biblatex" in ln:
                        print(f"    | {ln}")
            elif ext == ".blg":
                for ln in head_lines(p, 3):
                    if "iber" in ln or "BibTeX" in ln:
                        print(f"    | {ln}")
                        break
    if not any_found:
        print("  no recent .log/.bbl/.blg in the watched folders "
              "(build files cleaned, or the compile ran with an output directory)")
    if skipped:
        print(f"  [{skipped} older .log/.bbl/.blg files not shown; "
              "rerun with --forensics-days N to include them]")


def local_processes():
    print("\n== TeX processes running on THIS machine ==")
    try:
        out = subprocess.run(["tasklist"], capture_output=True, text=True,
                             timeout=30).stdout
    except Exception as e:
        print(f"  [tasklist failed: {e}]")
        return
    hits = [ln for ln in out.splitlines()
            if any(proc in ln.lower() for proc in TEX_PROCESSES)]
    print("\n".join(f"  {ln}" for ln in hits) if hits else "  none")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*", help="folders to watch (default: "
                    "auto-discovered tex folders under the root)")
    ap.add_argument("--root", default=os.getcwd(),
                    help="project root (default: current working directory)")
    ap.add_argument("--top", type=int, default=12,
                    help="most-recent files to list per folder (default 12)")
    ap.add_argument("--recent-min", type=int, default=30,
                    help="minutes within which a save counts as 'recent' (default 30)")
    ap.add_argument("--forensics-days", type=int, default=30,
                    help="show .log/.bbl/.blg headers only for files newer than "
                    "this many days (default 30)")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    folders = [os.path.abspath(f) for f in args.folders] or default_folders(root)
    now = dt.datetime.now()
    print(f"NOW: {now.strftime('%Y-%m-%d %H:%M:%S')}  (root: {root})")

    recent_any = False
    for folder in folders:
        print(f"\n== Most recent files in {folder} ==")
        files = list_recent(folder, args.top, now)
        for p, m in files:
            if (now - dt.datetime.fromtimestamp(m)).total_seconds() / 60 <= args.recent_min:
                recent_any = True

    scan_markers(root, now, args.recent_min)
    forensics(folders, now, args.forensics_days)
    local_processes()

    print(f"\nSUMMARY: files saved within the last {args.recent_min} min in the "
          f"watched folders: {'YES' if recent_any else 'no'}")


if __name__ == "__main__":
    main()
