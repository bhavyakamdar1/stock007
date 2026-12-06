"""
Publish Fin Terminal as a static website (GitHub Pages).

    python -m fin_terminal.publish                 # refresh stale stocks, then build _site/
    python -m fin_terminal.publish --symbols HAL,TCS   # also add these to the watchlist
    python -m fin_terminal.publish --skip-fetch    # rebuild the site from stored data only

Inputs / outputs (paths relative to the repository root):
  site/watchlist.txt          symbols to publish, one per line (# comments allowed)
  site/data/companies/*.json  last good fetch for each symbol (committed by the workflow)
  _site/                      the finished website (index.html, app.js, app.css, data/)

A failed fetch never deletes data: the previous copy stays published and the error is listed
in data/status.json, which the site shows.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import re
import shutil
import sys
import time

from .analysis import analyze_company
from .config import PROJECT_ROOT, STATIC_DIR
from .sources.nse import fetch_nse_pledge, fetch_nse_xbrl_fundamentals
from .sources.screener import fetch_screener_fundamentals
from .storage import company_summary
from .utils import _atomic_write_text, _clean_symbol

SITE_DIR = PROJECT_ROOT / "site"
DEFAULT_WATCHLIST = SITE_DIR / "watchlist.txt"
DEFAULT_DATA = SITE_DIR / "data"
DEFAULT_OUT = PROJECT_ROOT / "_site"
TIME_FMT = "%Y-%m-%d %H:%M"


# ---------- watchlist ----------
def read_watchlist(path):
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        sym = _clean_symbol(line.split("#", 1)[0])
        if sym and sym not in out:
            out.append(sym)
    return out


def add_to_watchlist(path, symbols):
    """Append new symbols to the watchlist file; returns the ones that were added."""
    path = Path(path)
    have = read_watchlist(path)
    new = [s for s in (_clean_symbol(x) for x in symbols) if s and s not in have]
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if text and not text.endswith("\n"):
            text += "\n"
        path.write_text(text + "".join(s + "\n" for s in new), encoding="utf-8")
    return new


# ---------- fetching ----------
def fetch_company(sym, source="nse"):
    """Official NSE XBRL first (unless source='screener'); Screener.in when NSE fails."""
    nse_err = None
    if source == "nse":
        try:
            return fetch_nse_xbrl_fundamentals(sym)
        except Exception as exc:
            nse_err = exc
    try:
        d = fetch_screener_fundamentals(sym)
    except Exception as exc:
        raise RuntimeError(f"NSE: {nse_err}; Screener.in: {exc}" if nse_err else str(exc))
    d["pledge"] = fetch_nse_pledge(d.get("symbol") or sym)
    d["analysis"] = analyze_company(d)
    return d


def _company_path(data_dir, sym):
    return Path(data_dir) / "companies" / f"{sym}.json"


def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def _age_hours(d, now):
    try:
        return (now - dt.datetime.strptime(d.get("fetched_at", ""), TIME_FMT)).total_seconds() / 3600.0
    except Exception:
        return float("inf")


def update_data(symbols, data_dir=DEFAULT_DATA, source="nse", max_age_hours=20.0, force=False,
                pause_s=2.0, fetch=fetch_company, log=print):
    """Refresh stale companies. Returns {symbol: error message} for the ones that failed."""
    now = dt.datetime.now()
    errors = {}
    for i, sym in enumerate(symbols):
        path = _company_path(data_dir, sym)
        old = _load(path)
        if old and not force and _age_hours(old, now) < max_age_hours:
            log(f"  {sym}: fresh ({old.get('fetched_at')}), skipped")
            continue
        try:
            d = fetch(sym, source=source)
            path.parent.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(path, json.dumps(d, ensure_ascii=False, indent=1))
            log(f"  {sym}: ok ({d.get('source_mode')})")
        except Exception as exc:
            errors[sym] = str(exc)[:300]
            log(f"  {sym}: FAILED - {errors[sym]}" + (" (keeping previous data)" if old else ""))
        if pause_s and i < len(symbols) - 1:
            time.sleep(pause_s)
    return errors


# ---------- site build ----------
def build_site(symbols, data_dir=DEFAULT_DATA, out_dir=DEFAULT_OUT, errors=None, repo=""):
    """Write the static website. Only symbols on the watchlist are published."""
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "data" / "companies").mkdir(parents=True)

    summaries, missing = [], []
    for sym in symbols:
        d = _load(_company_path(data_dir, sym))
        if not d:
            missing.append(sym)
            continue
        try:
            d["analysis"] = analyze_company(d)  # always publish with the current scoring rules
        except Exception:
            d.setdefault("analysis", {})
        (out_dir / "data" / "companies" / f"{sym}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        summaries.append(company_summary(d, sym))
    summaries.sort(key=lambda r: r.get("fetched_at") or "", reverse=True)
    (out_dir / "data" / "index.json").write_text(json.dumps(summaries, ensure_ascii=False), encoding="utf-8")

    errs = dict(errors or {})
    for sym in missing:
        errs.setdefault(sym, "No data yet")
    status = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "symbols": [s["symbol"] for s in summaries],
        "errors": errs,
    }
    (out_dir / "data" / "status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")

    for name in ("app.css", "app.js"):
        shutil.copy2(STATIC_DIR / name, out_dir / name)
    page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    page = page.replace('href="/static/app.css"', 'href="app.css"')
    cfg = json.dumps({"repo": re.sub(r"[^A-Za-z0-9_.\-/]", "", repo or "")})
    page = page.replace('<script src="/static/app.js"></script>',
                        f'<script>window.FIN_STATIC = {cfg};</script>\n<script src="app.js"></script>')
    if "window.FIN_STATIC" not in page or 'href="app.css"' not in page:
        raise RuntimeError("index.html layout changed: could not inject the static-site settings")
    (out_dir / "index.html").write_text(page, encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return status


def main(argv=None):
    p = argparse.ArgumentParser(prog="fin_terminal.publish", description="Build the Fin Terminal static website.")
    p.add_argument("--watchlist", default=str(DEFAULT_WATCHLIST))
    p.add_argument("--data", default=str(DEFAULT_DATA), help="Folder of stored company JSON")
    p.add_argument("--out", default=str(DEFAULT_OUT), help="Output folder for the website")
    p.add_argument("--symbols", default="", help="Comma/space separated symbols to add to the watchlist")
    p.add_argument("--source", choices=("nse", "screener"), default="nse", help="Preferred source (NSE falls back to Screener)")
    p.add_argument("--max-age-hours", type=float, default=20.0, help="Refetch data older than this")
    p.add_argument("--force", action="store_true", help="Refetch every symbol")
    p.add_argument("--skip-fetch", action="store_true", help="Only rebuild the site from stored data")
    p.add_argument("--repo", default="", help="owner/name, for the 'Add stocks' link (GitHub Actions sets GITHUB_REPOSITORY)")
    args = p.parse_args(argv)

    import os
    added = add_to_watchlist(args.watchlist, re.split(r"[,\s]+", args.symbols)) if args.symbols.strip() else []
    if added:
        print("Added to watchlist:", ", ".join(added))
    symbols = read_watchlist(args.watchlist)
    print(f"Watchlist: {len(symbols)} symbols")
    errors = {}
    if not args.skip_fetch:
        errors = update_data(symbols, args.data, source=args.source, max_age_hours=args.max_age_hours, force=args.force)
    status = build_site(symbols, args.data, args.out, errors=errors, repo=args.repo or os.environ.get("GITHUB_REPOSITORY", ""))
    print(f"Site built in {args.out}: {len(status['symbols'])} stocks published, {len(status['errors'])} with errors")
    if symbols and not status["symbols"]:
        print("ERROR: no stock could be published", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
