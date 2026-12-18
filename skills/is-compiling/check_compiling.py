#!/usr/bin/env python3
"""Gather evidence on whether a tex document is being compiled right now,
on this machine or (via synced build files) on another machine. Generic
version: documents are given as arguments or auto-discovered under the
current working directory.

Prints facts plus a per-document verdict; interpretation rules are in SKILL.md.

Usage:
    python check_compiling.py [TEXFILE ...] [--root DIR] [--watch-sec S]

With no arguments it checks every root document (a .tex containing
\\documentclass) found up to two levels below the root, newest first, up to 6.
"""
import argparse
import datetime as dt
import os
import subprocess
import time

ARTIFACT_EXTS = (".log", ".aux", ".bcf", ".bbl", ".blg", ".out",
                 ".synctex.gz", ".pdf")
FINISH_MARKERS = ("Output written on", "No pages of output",
                  "Here is how much of TeX's memory you used")
SKIP_DIRS = {".git", ".claude", ".vscode", ".texpadtmp", "archive", "old",
             "__pycache__", "node_modules"}


def age_str(mtime, now):
    secs = (now - dt.datetime.fromtimestamp(mtime)).total_seconds()
    if secs < 120:
        return f"{secs:5.0f} sec ago"
    if secs < 5400:
        return f"{secs/60:5.1f} min ago"
    if secs < 172800:
        return f"{secs/3600:5.1f} hr  ago"
    return f"{secs/86400:5.1f} day ago"


def stamp(mtime):
    return dt.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")


def default_docs(root):
    """Root documents (.tex with \\documentclass) up to 2 levels deep, newest first."""
    docs = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = os.path.relpath(dirpath, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirnames[:] = [d for d in dirnames
                       if d.lower() not in SKIP_DIRS and depth < 2]
        for f in filenames:
            if not f.lower().endswith(".tex") or "conflicted copy" in f.lower():
                continue
            p = os.path.join(dirpath, f)
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    head = fh.read(4000)
            except OSError:
                continue
            if "\\documentclass" in head:
                docs.append((os.path.getmtime(p), p))
    return [p for _, p in sorted(docs, reverse=True)[:6]]


def log_status(logpath):
    if not os.path.isfile(logpath):
        return "MISSING", ""
    try:
        with open(logpath, "rb") as fh:
            first = fh.readline().decode("utf-8", errors="replace").rstrip()
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 8192))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError as e:
        return f"UNREADABLE ({e})", ""
    done = any(m in tail for m in FINISH_MARKERS)
    return ("FINISHED" if done else "INCOMPLETE"), first


def check_doc(texpath, watch_sec, now):
    folder = os.path.dirname(texpath) or "."
    jobname = os.path.splitext(os.path.basename(texpath))[0]
    base = os.path.join(folder, jobname)
    print(f"\n=== {texpath} ===")
    if not os.path.isfile(texpath):
        print("  [tex file not found]")
        return

    busy = []
    try:
        for f in os.listdir(folder):
            if f.startswith(jobname) and "(busy)" in f.lower():
                busy.append(os.path.join(folder, f))
    except OSError:
        pass
    print("  busy markers:")
    if busy:
        for p in busy:
            m = os.path.getmtime(p)
            print(f"    {stamp(m)}  ({age_str(m, now)})  {os.path.basename(p)}")
    else:
        print("    none")

    print("  build artifacts:")
    watched = []
    for ext in ARTIFACT_EXTS:
        p = base + ext
        if os.path.isfile(p):
            m = os.path.getmtime(p)
            watched.append(p)
            print(f"    {stamp(m)}  ({age_str(m, now)})  {os.path.basename(p)}")
    tex_m = os.path.getmtime(texpath)
    print(f"    {stamp(tex_m)}  ({age_str(tex_m, now)})  {os.path.basename(texpath)} (source)")

    status, first = log_status(base + ".log")
    print(f"  .log status: {status}")
    if first:
        print(f"    | {first}")

    growing = []
    targets = watched + busy
    if targets and watch_sec > 0:
        before = {p: os.path.getsize(p) for p in targets if os.path.isfile(p)}
        time.sleep(watch_sec)
        for p, sz in before.items():
            try:
                now_sz = os.path.getsize(p)
            except OSError:
                growing.append(f"{os.path.basename(p)} (disappeared — just renamed/finished)")
                continue
            if now_sz != sz:
                growing.append(f"{os.path.basename(p)} ({sz} -> {now_sz} bytes)")
        try:
            new_busy = [f for f in os.listdir(folder)
                        if f.startswith(jobname) and "(busy)" in f.lower()
                        and os.path.join(folder, f) not in busy]
        except OSError:
            new_busy = []
        for f in new_busy:
            growing.append(f"{f} (appeared during the watch)")
    print(f"  changed during a {watch_sec}s watch:")
    if growing:
        for g in growing:
            print(f"    {g}")
    else:
        print("    nothing")

    pdf = base + ".pdf"
    if os.path.isfile(pdf):
        try:
            with open(pdf, "r+b"):
                pass
            print("  .pdf write lock: not locked")
        except PermissionError:
            print("  .pdf write lock: LOCKED (open in a viewer that blocks writing, "
                  "or a compile is writing it)")
        except OSError as e:
            print(f"  .pdf write lock: could not test ({e})")

    fresh_busy = any((now - dt.datetime.fromtimestamp(os.path.getmtime(p))).total_seconds()
                     < 300 for p in busy if os.path.isfile(p))
    log_fresh = (os.path.isfile(base + ".log") and
                 (now - dt.datetime.fromtimestamp(
                     os.path.getmtime(base + ".log"))).total_seconds() < 300)
    if growing or fresh_busy or (status == "INCOMPLETE" and log_fresh):
        print("  VERDICT: a compile appears to be running NOW")
    elif busy or status == "INCOMPLETE":
        print("  VERDICT: no live compile, but leftovers of one that did not finish "
              "(stale busy marker or incomplete .log)")
    else:
        print("  VERDICT: no sign of a compile in progress")


def local_processes():
    print("\n== TeX processes on THIS machine (with command lines) ==")
    cmd = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match "
           "'latex|biber|bibtex|texify|miktex' } | "
           "Select-Object ProcessId,Name,CommandLine | Format-List")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                             capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception as e:
        print(f"  [process query failed: {e}]")
        return
    print(out if out else "  none")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("texfiles", nargs="*",
                    help="tex documents to check (default: root documents found "
                    "under the root directory)")
    ap.add_argument("--root", default=os.getcwd(),
                    help="directory to search for root documents (default: cwd)")
    ap.add_argument("--watch-sec", type=int, default=4,
                    help="seconds to watch for file growth (default 4; 0 to skip)")
    args = ap.parse_args()

    root = os.path.abspath(args.root)
    texfiles = [os.path.abspath(t) for t in args.texfiles] or default_docs(root)
    now = dt.datetime.now()
    print(f"NOW: {now.strftime('%Y-%m-%d %H:%M:%S')}")
    if not texfiles:
        print(f"No root documents (.tex with \\documentclass) found under {root}")
        return
    local_processes()
    for tf in texfiles:
        check_doc(tf, args.watch_sec, dt.datetime.now())


if __name__ == "__main__":
    main()
