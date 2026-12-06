"""
Read-only bridge to the separate Scan 007 scanner.

Scan 007 lives outside this repository. Its folder is set with --scan007-dir,
FIN_TERMINAL_SCAN007_DIR or "scan007_dir" in fin_terminal_config.json; by default
the data folder and ../STOCK PIC are searched (the original layout).

Files used (all optional):
  signal_history.csv     picks to import (columns: symbol, status; only ACTIVE rows)
  nse_history.db         price fallback (table equity_bars: symbol, trade_date, close, high, low)
  ind_nifty500list.csv   sector fallback (columns: symbol, industry / sector)
"""
import csv
from contextlib import closing
import sqlite3

from .config import settings

SIGNALS_FILE = "signal_history.csv"
PRICE_DB_FILE = "nse_history.db"
NIFTY500_FILE = "ind_nifty500list.csv"


def _read_csv_rows(path):
    """(lower-cased header, rows) using the csv module, so quoted commas and a UTF-8 BOM are handled."""
    with open(path, newline="", encoding="utf-8-sig", errors="ignore") as fh:
        rows = [r for r in csv.reader(fh) if r and any(c.strip() for c in r)]
    if not rows:
        return [], []
    return [c.strip().lower() for c in rows[0]], [[c.strip() for c in r] for r in rows[1:]]


def _local_price_and_sector_fallback(symbol):
    """Fallback to Scan 007's nse_history.db & ind_nifty500list.csv when the NSE quote API is rate-limited."""
    symbol = str(symbol or "").strip().upper()
    price, high52, low52, sector = None, None, None, None
    db_p = settings.scan007_file(PRICE_DB_FILE)
    if db_p is not None:
        try:
            with closing(sqlite3.connect(f"file:{db_p}?mode=ro", uri=True, timeout=10)) as conn:
                rows = conn.execute(
                    "SELECT close, high, low FROM equity_bars WHERE symbol = ? ORDER BY trade_date DESC LIMIT 252",
                    (symbol,),
                ).fetchall()
            if rows:
                price = round(float(rows[0][0]), 2)
                high52 = round(max(float(r[1]) for r in rows), 2)
                low52 = round(min(float(r[2]) for r in rows), 2)
        except Exception:
            pass
    csv_p = settings.scan007_file(NIFTY500_FILE)
    if csv_p is not None:
        try:
            hdr, rows = _read_csv_rows(csv_p)
            sym_i = hdr.index("symbol") if "symbol" in hdr else 0
            sec_i = next((i for i, c in enumerate(hdr) if c in ("industry", "sector", "basic industry")), -1)
            if sec_i >= 0:
                for parts in rows:
                    if len(parts) > max(sym_i, sec_i) and parts[sym_i].upper() == symbol:
                        sector = parts[sec_i] or None
                        break
        except Exception:
            pass
    return price, high52, low52, sector


def find_scan007_symbols():
    """ACTIVE symbols from Scan 007's signal_history.csv, in file order, without duplicates."""
    for d in settings.scan007_dirs():
        p = d / SIGNALS_FILE
        if not p.exists():
            continue
        try:
            hdr, rows = _read_csv_rows(p)
        except Exception:
            continue
        if not rows:
            continue
        sym_i = hdr.index("symbol") if "symbol" in hdr else 0
        st_i = hdr.index("status") if "status" in hdr else -1
        syms = []
        for parts in rows:
            if len(parts) <= sym_i:
                continue
            if st_i >= 0 and len(parts) > st_i and parts[st_i].upper() != "ACTIVE":
                continue
            s = parts[sym_i].upper()
            if s and s not in syms:
                syms.append(s)
        return syms
    return []


def scan007_status():
    """Where Fin Terminal is looking for Scan 007, and which files it found (shown in the UI)."""
    return {
        "configured_dir": str(settings.scan007_dir) if settings.scan007_dir else None,
        "search_dirs": [str(d) for d in settings.scan007_dirs()],
        "files": {
            name: (str(settings.scan007_file(name)) if settings.scan007_file(name) else None)
            for name in (SIGNALS_FILE, PRICE_DB_FILE, NIFTY500_FILE)
        },
    }
