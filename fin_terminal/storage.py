"""SQLite cache of fetched company data (one JSON blob per symbol)."""
import datetime as dt
import json
import sqlite3

from .analysis import analyze_company
from .config import settings


def _open_db():
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.db_path), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS companies (
            symbol TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sector TEXT NOT NULL,
            source_mode TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            data_json TEXT NOT NULL
        );
        """
    )
    return conn


def save_company_db(symbol, payload):
    conn = _open_db()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO companies(symbol, name, sector, source_mode, fetched_at, data_json)
            VALUES (?,?,?,?,?,?)
            """,
            (
                symbol,
                payload.get("name", symbol),
                payload.get("sector", "N/A"),
                payload.get("source_mode", "consolidated"),
                payload.get("fetched_at", dt.datetime.now().strftime("%Y-%m-%d %H:%M")),
                json.dumps(payload, ensure_ascii=False),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def load_company_db(symbol):
    conn = _open_db()
    try:
        row = conn.execute(
            "SELECT data_json FROM companies WHERE symbol = ?", (symbol.upper(),)
        ).fetchone()
        if not row:
            return None
        d = json.loads(row[0])
        if not d.get("source_url"):
            sym_u = d.get("symbol", symbol.upper())
            mode = d.get("source_mode", "consolidated")
            d["source_url"] = (
                f"https://www.screener.in/company/{sym_u}/consolidated/"
                if mode == "consolidated"
                else f"https://www.screener.in/company/{sym_u}/"
            )
        # Always refresh derived analytics (Piotroski, DuPont, Ratios, DCF) from stored raw tables;
        # if the current rules cannot score an old row, keep the analysis it was saved with.
        try:
            d["analysis"] = analyze_company(d)
        except Exception:
            d.setdefault("analysis", {})
        return d
    finally:
        conn.close()


def company_summary(d, symbol=None, name=None, sector=None, fetched_at=None):
    """Watchlist / peer-table row for one company payload (scores recomputed with the current rules)."""
    try:
        an = analyze_company(d)
    except Exception:
        an = d.get("analysis") or {}
    rt = d.get("ratios") or {}
    return {
        "symbol": symbol or d.get("symbol"),
        "name": name or d.get("name") or symbol,
        "sector": sector or d.get("sector") or "N/A",
        "fetched_at": fetched_at or d.get("fetched_at", ""),
        "source_mode": d.get("source_mode", ""),
        "price": rt.get("Current Price"),
        "mcap": rt.get("Market Cap"),
        "pe": rt.get("Stock P/E"),
        "roce": rt.get("ROCE"),
        "roe": rt.get("ROE"),
        "score": an.get("score", 0),
        "grade": an.get("grade", "N/A"),
        "metrics": an.get("peer_metrics", {}),
    }


def list_companies_db():
    conn = _open_db()
    try:
        rows = conn.execute(
            "SELECT symbol, name, sector, fetched_at, data_json FROM companies ORDER BY fetched_at DESC"
        ).fetchall()
        out = []
        for sym, name, sector, fetched_at, dj in rows:
            try:
                out.append(company_summary(json.loads(dj), sym, name, sector, fetched_at))
            except Exception:
                continue
        return out
    finally:
        conn.close()


def delete_company_db(symbol):
    conn = _open_db()
    try:
        conn.execute("DELETE FROM companies WHERE symbol = ?", (symbol.upper(),))
        conn.commit()
    finally:
        conn.close()
