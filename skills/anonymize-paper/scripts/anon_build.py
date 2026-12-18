"""Build the anonymous paper, the title page, and the named paper in a scratch folder.

Usage:
  python anon_build.py ROOT.tex --build-dir DIR [--targets anon title named]
                       [--wrapper ROOT_anon.tex] [--title-page title_page.tex]
                       [--engine pdflatex|xelatex|lualatex]

Each target is compiled from the root file's folder with -output-directory=DIR/<target>,
so that no build files are written into the paper's folder:

  anon    the wrapper (default ROOT_anon.tex): engine -> biber/bibtex -> engine -> engine
  title   the title page (default title_page.tex next to the root): engine -> engine
  named   ROOT.tex itself, same sequence as anon (used to compare the two versions)

The bibliography backend is read from the root file's preamble: biblatex uses biber unless
backend=bibtex is set; \\bibliography{...} uses bibtex; otherwise no bibliography run.

For each target the script prints
  RESULT <target> ok|FAILED pdf=<path> pages=<n> errors=<n> undefined=<n>
followed by the error lines and undefined-reference warnings from the log, if any.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from anon_common import strip_comment  # noqa: E402


def read_clean(path):
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(strip_comment(line) for line in raw.split("\n"))


def detect_backend(root_text, all_text):
    if re.search(r"\{biblatex\}", root_text):
        m = re.search(r"\\usepackage\s*\[([^\]]*)\]\s*\{biblatex\}", root_text, re.S)
        if m and re.search(r"backend\s*=\s*bibtex", m.group(1)):
            return "bibtex"
        return "biber"
    if re.search(r"\\bibliography\s*\{", all_text):
        return "bibtex"
    return "none"


def collect_text(root):
    """Root text plus the text of every tex file it inputs (for backend and \\include detection)."""
    seen, order = set(), []

    def go(p):
        p = p.resolve()
        if p in seen or not p.exists():
            return
        seen.add(p)
        t = read_clean(p)
        order.append(t)
        for m in re.finditer(r"\\(?:input|include|subfile)\s*\{([^}]+)\}", t):
            a = m.group(1).strip()
            a = a if a.lower().endswith(".tex") else a + ".tex"
            cand = root.parent / a
            if not cand.exists():
                cand = p.parent / a
            go(cand)
    go(root)
    return "\n".join(order)


def run(cmd, cwd, env=None, timeout=1800):
    try:
        p = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", errors="replace")
    except FileNotFoundError:
        return 127, f"{cmd[0]} not found on PATH"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} timed out after {timeout} seconds"


def page_count(pdf):
    try:
        import fitz
        with fitz.open(str(pdf)) as d:
            return d.page_count
    except Exception:
        return "?"


def build(texfile, outdir, engine, backend, include_dirs):
    workdir = texfile.parent
    outdir.mkdir(parents=True, exist_ok=True)
    for sub in include_dirs:                       # \include writes aux files into subfolders
        (outdir / sub).mkdir(parents=True, exist_ok=True)
    job = texfile.stem
    latex = [engine, "-interaction=nonstopmode", f"-output-directory={outdir.as_posix()}", texfile.name]
    notes = []
    code, out = run(latex, workdir)
    if code in (124, 127):
        return False, [out]
    if backend == "biber":
        code, out = run(["biber", "--input-directory", outdir.as_posix(), "--output-directory", outdir.as_posix(), job], workdir)
        if code != 0:
            notes.append("biber: " + " / ".join(l for l in out.splitlines() if "ERROR" in l or "WARN" in l)[:600]
                         or f"biber exit code {code}")
    elif backend == "bibtex":
        env = dict(os.environ)
        sep = os.pathsep
        env["BIBINPUTS"] = workdir.as_posix() + sep + env.get("BIBINPUTS", "")
        env["BSTINPUTS"] = workdir.as_posix() + sep + env.get("BSTINPUTS", "")
        code, out = run(["bibtex", job], outdir, env=env)
        if code != 0:
            notes.append("bibtex: " + " / ".join(out.splitlines()[-6:])[:600])
    passes = 2 if backend != "none" else 1
    for _ in range(passes):
        code, out = run(latex, workdir)
    return True, notes


def read_log(outdir, job):
    log = outdir / f"{job}.log"
    if not log.exists():
        return ["no log file was written"], []
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    errors, undefined = [], []
    for i, line in enumerate(lines):
        if line.startswith("!"):
            errors.append(" ".join(l.strip() for l in lines[i:i + 3]))
        elif re.search(r"(Reference|Citation) .* undefined|There were undefined|undefined references", line):
            undefined.append(line.strip())
    return errors, undefined


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--build-dir", required=True)
    ap.add_argument("--targets", nargs="+", default=["anon", "title", "named"], choices=["anon", "title", "named"])
    ap.add_argument("--wrapper")
    ap.add_argument("--title-page")
    ap.add_argument("--engine")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    root = Path(args.root).resolve()
    if not root.exists():
        sys.exit(f"ERROR: {root} not found")
    bdir = Path(args.build_dir).resolve()
    wrapper = Path(args.wrapper).resolve() if args.wrapper else root.with_name(root.stem + "_anon.tex")
    title = Path(args.title_page).resolve() if args.title_page else root.with_name("title_page.tex")

    root_text = read_clean(root)
    all_text = collect_text(root)
    backend = detect_backend(root_text, all_text)
    engine = args.engine
    if not engine:
        raw_head = "\n".join(root.read_text(encoding="utf-8", errors="replace").splitlines()[:10])
        m = re.search(r"!TEX\s+(?:TS-)?program\s*=\s*(\w+)", raw_head, re.I)
        if m and m.group(1).lower() in ("xelatex", "lualatex", "pdflatex"):
            engine = m.group(1).lower()
        elif re.search(r"\{fontspec\}|\{unicode-math\}", root_text):
            engine = "xelatex"
        else:
            engine = "pdflatex"
    include_dirs = sorted({str(Path(m.group(1).strip()).parent) for m in re.finditer(r"\\include\s*\{([^}]+)\}", all_text)} - {"."})
    print(f"BUILD\tengine={engine}\tbackend={backend}\tbuild-dir={bdir.as_posix()}")

    plan = {"anon": (wrapper, backend), "title": (title, "none"), "named": (root, backend)}
    failed = False
    for target in args.targets:
        tex, be = plan[target]
        if not tex.exists():
            print(f"RESULT\t{target}\tFAILED\t{tex.name} does not exist")
            failed = True
            continue
        if tex.parent != root.parent:
            print(f"RESULT\t{target}\tFAILED\t{tex.name} must be in the same folder as the root file")
            failed = True
            continue
        outdir = bdir / target
        pdf = outdir / f"{tex.stem}.pdf"
        if pdf.exists():
            pdf.unlink()                           # never report a PDF left by an earlier build
        ok, notes = build(tex, outdir, engine, be, include_dirs)
        if target == "title" and ok:               # a second pass settles footnote marks and links
            run([engine, "-interaction=nonstopmode", f"-output-directory={outdir.as_posix()}", tex.name], tex.parent)
        errors, undefined = read_log(outdir, tex.stem)
        good = ok and pdf.exists() and not errors
        failed = failed or not good
        print(f"RESULT\t{target}\t{'ok' if good else 'FAILED'}\tpdf={pdf.as_posix() if pdf.exists() else 'none'}"
              f"\tpages={page_count(pdf) if pdf.exists() else 0}\terrors={len(errors)}\tundefined={len(undefined)}")
        for n in notes:
            print(f"NOTE\t{target}\t{n}")
        for e in errors[:15]:
            print(f"ERROR\t{target}\t{e[:300]}")
        for u in undefined[:15]:
            print(f"UNDEFINED\t{target}\t{u[:200]}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
