"""Assemble the Relay project book: chapters + generated appendices -> HTML -> PDF."""
import ast
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz  # PyMuPDF

BOOK = Path(__file__).resolve().parent
ROOT = BOOK.parent
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT_PDF = ROOT / "RELAY_PROJECT_BOOK.pdf"
esc = html.escape


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- generated appendices
def schema_appendix() -> str:
    tree = ast.parse(read(ROOT / "models.py"))
    out = []
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        table, cols = None, []
        for st in cls.body:
            if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name):
                name = st.targets[0].id
                if name == "__tablename__":
                    table = ast.literal_eval(st.value)
                elif isinstance(st.value, ast.Call) and getattr(st.value.func, "id", "") == "Column":
                    args = [ast.unparse(a) for a in st.value.args]
                    kws = [f"{k.arg}={ast.unparse(k.value)}" for k in st.value.keywords]
                    typ = args[0] if args else "?"
                    rest = ", ".join(args[1:] + kws)
                    cols.append((name, typ, rest))
        if not table:
            continue
        doc = ast.get_docstring(cls) or ""
        rows = "".join(
            f"<tr><td><code>{esc(n)}</code></td><td>{esc(t)}</td><td>{esc(r)}</td></tr>" for n, t, r in cols
        )
        out.append(
            f"<h3>{esc(cls.name)} <small style='color:#5b6b7c'>— table <code>{esc(table)}</code></small></h3>"
            + (f"<p>{esc(' '.join(doc.split()))}</p>" if doc else "")
            + f"<table><tr><th style='width:30%'>Column</th><th style='width:22%'>Type</th><th>Options / constraints</th></tr>{rows}</table>"
        )
    return "\n".join(out)


def routes_appendix() -> str:
    text = read(ROOT / "main.py")
    pat = re.compile(
        r'@app\.(get|post|delete|put|patch)\(\s*"([^"]+)"([^\n]*)\)[ \t]*\n(?:async\s+)?def\s+(\w+)\(',
        re.S,
    )
    rows = []
    for m in pat.finditer(text):
        verb, path, extra, fn = m.groups()
        sig = text[m.end(): m.end() + 400].split("):")[0]
        blob = sig + extra
        if "verify_owner" in blob:
            auth = "Owner (Firebase + allowlist)"
        elif "verify_firebase_user" in blob:
            auth = "Firebase ID token"
        elif "verify_api_key" in blob:
            auth = "Relay API key"
        elif "webhooks" in path:
            auth = "Paddle HMAC signature"
        else:
            auth = "Public"
        status = re.search(r"status_code=(\d+)", extra)
        rows.append((verb.upper(), path, fn, auth, status.group(1) if status else "200"))
    body = "".join(
        f"<tr><td><b>{v}</b></td><td><code>{esc(p)}</code></td><td>{esc(a)}</td><td>{s}</td><td><code>{esc(f)}</code></td></tr>"
        for v, p, f, a, s in rows
    )
    return (
        f"<table><tr><th>Verb</th><th>Path</th><th>Authentication</th><th>Success</th><th>Handler</th></tr>{body}</table>",
        len(rows),
    )


def env_appendix() -> str:
    seen = {}
    pat = re.compile(r'os\.(?:getenv|environ\.get)\(\s*["\']([A-Z0-9_]+)["\'](?:\s*,\s*([^)]*?))?\)')
    for f in sorted(ROOT.glob("*.py")) + sorted((ROOT / "evals").glob("*.py")):
        for m in pat.finditer(read(f)):
            name, default = m.group(1), (m.group(2) or "").strip()
            seen.setdefault(name, [set(), default])[0].add(f.name)
            if default and not seen[name][1]:
                seen[name][1] = default
    for line in read(ROOT / ".env.example").splitlines():
        m = re.match(r"#?\s*([A-Z][A-Z0-9_]{3,})=", line)
        if m:
            seen.setdefault(m.group(1), [set(), ""])[0].add(".env.example")
    rows = "".join(
        f"<tr><td><code>{esc(n)}</code></td><td>{esc(', '.join(sorted(files)))}</td><td><code>{esc(d[:60])}</code></td></tr>"
        for n, (files, d) in sorted(seen.items())
    )
    return (
        f"<table><tr><th>Variable</th><th>Referenced in</th><th>Code default</th></tr>{rows}</table>",
        len(seen),
    )


def tests_appendix() -> str:
    out, total = [], 0
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(read(f))
        names = []
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_"):
                names.append((n.name, ast.get_docstring(n) or ""))
        total += len(names)
        rows = "".join(
            f"<tr><td>{i}</td><td><code>{esc(n)}</code></td><td>{esc(' '.join(d.split())[:160])}</td></tr>"
            for i, (n, d) in enumerate(names, 1)
        )
        out.append(
            f"<h3>{esc(f.name)} <small style='color:#5b6b7c'>({len(names)} test functions)</small></h3>"
            f"<table><tr><th style='width:6%'>#</th><th style='width:52%'>Test</th><th>Docstring</th></tr>{rows}</table>"
        )
    return "\n".join(out), total


SOURCE_FILES = [
    "main.py", "pipeline.py", "models.py", "owner.py", "database.py",
    "firebase_identity.py", "seed.py", "seed_db.py", "render.yaml", "requirements.txt",
    "evals/run_model_routing_eval.py",
]
SOURCE_FILES += sorted(
    str(p.relative_to(ROOT)).replace("\\", "/")
    for p in (ROOT / "frontend" / "src").rglob("*")
    if p.suffix in {".ts", ".tsx"}
)


def source_appendix() -> tuple[str, int]:
    parts, lines_total = [], 0
    for rel in SOURCE_FILES:
        p = ROOT / rel
        if not p.exists():
            continue
        lines = read(p).splitlines()
        lines_total += len(lines)
        w = len(str(len(lines)))
        body = "\n".join(f"<span class='ln'>{i:>{w}}</span>  {esc(l)}" for i, l in enumerate(lines, 1))
        parts.append(
            f"<section class='src'><h2>{esc(rel)} <small style='color:#5b6b7c;font-weight:400'>— {len(lines)} lines</small></h2><pre>{body}</pre></section>"
        )
    return "\n".join(parts), lines_total


# ---------------------------------------------------------------- assembly
def build_html(toc_pages: dict[str, int] | None) -> tuple[str, list[tuple[int, str, str]]]:
    chapters = sorted((BOOK / "chapters").glob("*.html"))
    body_parts, headings = [], []
    counter = [0]
    stats = {}
    routes_html, n_routes = routes_appendix()
    env_html, n_env = env_appendix()
    tests_html, n_tests = tests_appendix()
    src_html, n_lines = source_appendix()
    stats.update(nroutes=str(n_routes), nenvs=str(n_env), ntests=str(n_tests), srclines=str(n_lines),
                 nfiles=str(len([f for f in SOURCE_FILES if (ROOT / f).exists()])))
    gen = {
        "@@SCHEMA@@": schema_appendix(), "@@ROUTES@@": routes_html, "@@ENV@@": env_html,
        "@@TESTS@@": tests_html, "@@SOURCE@@": src_html,
    }
    for ch in chapters:
        t = read(ch)
        for k, v in gen.items():
            t = t.replace(k, v)
        for k, v in stats.items():
            t = t.replace(f"@@{k.upper()}@@", v)

        def mark(m):
            counter[0] += 1
            lvl, attrs, inner = m.group(1), m.group(2), m.group(3)
            hid = f"h{counter[0]}"
            plain = re.sub(r"<[^>]+>", "", inner)
            plain = re.sub(r"\s+", " ", plain).strip()
            headings.append((int(lvl), hid, plain))
            return f'<h{lvl}{attrs} id="{hid}"><span class="mk">§§{hid}§§</span>{inner}</h{lvl}>'

        t = re.sub(r"<h([12])([^>]*)>(.*?)</h\1>", mark, t, flags=re.S)
        body_parts.append(t)

    def entry(lvl, hid, text):
        pg = (toc_pages or {}).get(hid, "")
        cls = {1: "l1", 2: "l2"}[lvl]
        return f'<div class="e {cls}"><span class="t">{esc(text)}</span><span class="d"></span><span>{pg}</span></div>'

    toc_items = [entry(l, h, t) for l, h, t in headings if not (l == 2 and len(t) > 90)]
    toc = '<section class="toc" style="break-before:page"><h1>Contents</h1>' + "\n".join(toc_items) + "</section>"

    cover = """<section class="cover"><div class="orb1"></div><div class="orb2"></div>
<div class="inner"><div class="logo"><span class="tile">r</span> relay.</div>
<h1>The Relay<br>Project Book</h1><div class="rule"></div>
<div class="sub">A complete technical, product, security and financial account of an AI gateway with prompt optimisation, prepaid billing and an owner console.</div></div>
<div class="meta">Repository: HappyJeswani/PROMPT-OPTIMISER<br>Edition 1.0 &nbsp;·&nbsp; Prepared from the project source tree</div></section>"""
    first = body_parts[0] if body_parts else ""
    rest = "".join(body_parts[1:])
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'><title>Relay Project Book</title>"
        f"<style>{read(BOOK / 'style.css')}\n.mk{{position:absolute;font-size:1px;color:transparent;}}</style></head><body>"
        + cover + first + toc + rest + "</body></html>"
    )
    return doc, headings


def render(doc: str, pdf: Path) -> None:
    html_path = BOOK / "book.html"
    html_path.write_text(doc, encoding="utf-8")
    prof = tempfile.mkdtemp(prefix="chrome_prof_")
    try:
        subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--no-first-run", "--disable-extensions",
             f"--user-data-dir={prof}", "--no-pdf-header-footer", "--virtual-time-budget=20000",
             f"--print-to-pdf={pdf}", html_path.as_uri()],
            check=True, timeout=900,
        )
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def locate(pdf: Path, headings) -> dict[str, int]:
    pages = {}
    with fitz.open(pdf) as d:
        for i, page in enumerate(d):
            for m in re.finditer(r"§§(h\d+)§§", page.get_text()):
                pages.setdefault(m.group(1), i + 1)
    return pages


def main():
    tmp1 = BOOK / "pass1.pdf"
    doc, headings = build_html(None)
    render(doc, tmp1)
    pages = locate(tmp1, headings)
    doc, _ = build_html(pages)
    render(doc, OUT_PDF)
    pages2 = locate(OUT_PDF, headings)
    if pages2 != pages:
        print("TOC shifted; re-rendering")
        doc, _ = build_html(pages2)
        render(doc, OUT_PDF)
    tmp1.unlink(missing_ok=True)
    with fitz.open(OUT_PDF) as d:
        print("PAGES:", len(d))


if __name__ == "__main__":
    sys.exit(main())
