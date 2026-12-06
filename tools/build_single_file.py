"""Bundle the fin_terminal package into one drop-in dist/fin_terminal.py.  Usage: python tools/build_single_file.py"""
import ast, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "fin_terminal.py"
OUT.parent.mkdir(parents=True, exist_ok=True)
PKG = ROOT / "fin_terminal"
MODS = ["utils", "config", "tables", "analysis", "storage", "notes", "scan007", "sources/xbrl",
        "sources/screener", "sources/bse", "sources/announcements", "sources/nse", "crosscheck",
        "server", "launcher"]
version = ast.literal_eval(next(l.split("=", 1)[1] for l in (PKG / "__init__.py").read_text().splitlines() if l.startswith("__version__")))

std_imports, bodies = [], []
for m in MODS:
    src = (PKG / f"{m}.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    drop = set()
    # module docstring
    if tree.body and isinstance(tree.body[0], ast.Expr) and isinstance(tree.body[0].value, ast.Constant):
        drop.update(range(tree.body[0].lineno - 1, tree.body[0].end_lineno))
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            drop.update(range(n.lineno - 1, n.end_lineno))
            if isinstance(n, ast.ImportFrom) and n.level:
                continue  # intra-package import: everything is in one file now
            seg = "".join(lines[n.lineno - 1:n.end_lineno]).strip()
            if seg not in std_imports:
                std_imports.append(seg)
    body = "".join(l for i, l in enumerate(lines) if i not in drop).strip("\n")
    bodies.append(f"# {'=' * 20} {m.replace('/', '.')} {'=' * 20}\n{body}\n")

code = "\n\n".join(bodies)

def sub(old, new, count=1):
    global code
    n = code.count(old)
    assert n == count, (old, n)
    code = code.replace(old, new)

# Single file: data, launchers and Scan 007 lookup sit next to this script (as in the original)
sub("PROJECT_ROOT = Path(__file__).resolve().parent.parent\nPACKAGE_DIR = Path(__file__).resolve().parent\nSTATIC_DIR = PACKAGE_DIR / \"static\"\n",
    "PROJECT_ROOT = Path(__file__).resolve().parent\n")
# Embedded dashboard instead of static files
static = {n: (PKG / "static" / n).read_text(encoding="utf-8") for n in ("index.html", "app.css", "app.js")}
for n, t in static.items():
    assert '"""' not in t, n
emb = "\n".join(f'_STATIC_{n.replace(".", "_").upper()} = r"""{t}"""\n' for n, t in static.items())
sub('''STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}''', '''STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
_EMBEDDED = {"index.html": _STATIC_INDEX_HTML, "app.css": _STATIC_APP_CSS, "app.js": _STATIC_APP_JS}''')
sub('''            try:
                self._send(200, (STATIC_DIR / fname).read_bytes(), ctype)
            except OSError:
                self._json(500, {"error": f"Missing static file {fname}"})
            return''', '''            self._send(200, _EMBEDDED[fname], ctype)
            return''')
# Launchers run this script directly
script_cmd = 'f\'sh.Run """{runner}"" ""{Path(__file__).resolve()}"" --app", 0, False\\r\\n\''
sub('f\'sh.Run """{runner}"" -m fin_terminal --app", 0, False\\r\\n\'', script_cmd)
sub('f\'start "" "{runner}" -m fin_terminal --app\\r\\n\'', 'f\'start "" "{runner}" "%~dp0{Path(__file__).name}" --app\\r\\n\'')
sub('f\'exec "{py_exe}" -m fin_terminal --app "$@"\\n\'', 'f\'exec "{py_exe}" "{Path(__file__).resolve()}" --app "$@"\\n\'')
sub('They run `python -m fin_terminal` with', 'They run this script with')
sub('prog="fin_terminal"', 'prog="fin_terminal.py"')

header = f'''"""
Fin Terminal v{version} — Standalone Fundamental & Financial Analysis Terminal (single-file edition).
Isolated companion to Scan 007 (runs on 127.0.0.1:8708 with its own SQLite DB).

Drop-in replacement for the original fin_terminal.py: keep it in the same folder and your
cache (fin_analysis.db), notes (fin_thesis_state.json) and ARCHIVE backups are used as before.

Run:      python fin_terminal.py            (needs:  pip install requests)
Options:  --port 8710   --data-dir PATH   --scan007-dir "D:/STOCK PIC"   --no-browser
          (also FIN_TERMINAL_PORT / FIN_TERMINAL_DATA_DIR / FIN_TERMINAL_SCAN007_DIR,
           or fin_terminal_config.json next to this file: {{"port": 8708, "scan007_dir": "../STOCK PIC"}})

Features:
  1. On-Demand NSE Stock Fundamental Analyzer (NSE XBRL -> BSE XBRL -> Screener.in)
  2. 5-Pillar Fundamental Health Scorecard (Growth, Profitability, Cash Quality, Balance Sheet, Valuation)
  3. Automated Red-Flag Scanner, Piotroski F-Score, DuPont, Detailed Ratio Library
  4. Interactive Intrinsic Value Sandbox (DCF with sensitivity matrix; justified P/B for lenders)
  5. Quarterly, Annual P&L, Balance Sheet, Cash Flow, Ratios & Shareholding Tables + SVG Charts
  6. Corporate Announcements, Peer Comparison, NSE vs Screener Audit
  7. Private Research Notes, 1-Click Scan 007 Import, JSON Backup/Restore

Generated from the fin_terminal package in github.com/bhavyakamdar1/stock007.
Not investment advice. For personal financial research only.
"""
'''
out = header + "\n".join(std_imports) + f"\n\n__version__ = {version!r}\n\n# ==================== embedded dashboard (HTML / CSS / JS) ====================\n" + emb + "\n\n" + code + '''

if __name__ == "__main__":
    sys.exit(main())
'''
OUT.write_text(out, encoding="utf-8")
print(OUT, len(out.splitlines()), "lines")
