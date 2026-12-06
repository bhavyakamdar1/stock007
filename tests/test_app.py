"""Config resolution, Scan 007 bridge, SQLite cache, notes persistence and the HTTP server/API."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import threading

import pytest

from fin_terminal import config, notes, scan007, server, storage
from fin_terminal.sources.screener import parse_screener_html

from conftest import screener_page


# ---------- config ----------
def test_configure_priority(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "settings", config.Settings())
    (tmp_path / config.CONFIG_FILE_NAME).write_text(json.dumps({"port": 9001, "scan007_dir": "s07"}))
    s = config.configure(data_dir=str(tmp_path), environ={})
    assert s.port == 9001 and s.scan007_dir == (tmp_path / "s07").resolve()  # relative to the data folder
    s = config.configure(data_dir=str(tmp_path), environ={"FIN_TERMINAL_PORT": "9002"})
    assert s.port == 9002
    s = config.configure(port=9003, data_dir=str(tmp_path), environ={"FIN_TERMINAL_PORT": "9002"})
    assert s.port == 9003
    with pytest.raises(ValueError):
        config.configure(port=70000, data_dir=str(tmp_path), environ={})


def test_default_scan007_search_dirs(tmp_path):
    s = config.Settings(data_dir=tmp_path)
    assert s.scan007_dirs() == [tmp_path, tmp_path.parent / "STOCK PIC"]


# ---------- Scan 007 ----------
def test_scan007_symbols_csv_with_bom_and_quoted_commas(data_dir):
    (data_dir / "scan007" / "signal_history.csv").write_text(
        '﻿Symbol,Name,Status\nTCS,"Tata Consultancy Services, Ltd",ACTIVE\n'
        'INFY,Infosys,CLOSED\nhal,"Hindustan Aeronautics, Ltd",active\nTCS,dup,ACTIVE\n\n',
        encoding="utf-8",
    )
    assert scan007.find_scan007_symbols() == ["TCS", "HAL"]
    st = scan007.scan007_status()
    assert st["files"]["signal_history.csv"].endswith("signal_history.csv")
    assert st["files"]["nse_history.db"] is None


def test_scan007_missing_folder_returns_empty(data_dir):
    assert scan007.find_scan007_symbols() == []
    assert scan007._local_price_and_sector_fallback("TCS") == (None, None, None, None)


def test_scan007_price_and_sector_fallback(data_dir):
    s07 = data_dir / "scan007"
    with closing(sqlite3.connect(s07 / "nse_history.db")) as conn:
        conn.execute("CREATE TABLE equity_bars (symbol TEXT, trade_date TEXT, close REAL, high REAL, low REAL)")
        conn.executemany("INSERT INTO equity_bars VALUES (?,?,?,?,?)", [
            ("TCS", "2024-03-28", 3900, 3950, 3850), ("TCS", "2024-03-27", 3800, 4250, 3700),
            ("INFY", "2024-03-28", 1500, 1510, 1490),
        ])
        conn.commit()
    (s07 / "ind_nifty500list.csv").write_text(
        'Company Name,Industry,Symbol\n"Tata Consultancy Services, Ltd.",Information Technology,TCS\n', encoding="utf-8")
    assert scan007._local_price_and_sector_fallback("tcs") == (3900.0, 4250.0, 3700.0, "Information Technology")


# ---------- storage & notes ----------
def test_storage_round_trip(data_dir):
    d = parse_screener_html("ACME", screener_page())
    storage.save_company_db("ACME", d)
    got = storage.load_company_db("acme")
    assert got["name"] == "Acme Industries Ltd" and got["analysis"]["grade"] == d["analysis"]["grade"]
    wl = storage.list_companies_db()
    assert [w["symbol"] for w in wl] == ["ACME"] and wl[0]["price"] == 640.0
    storage.delete_company_db("acme")
    assert storage.load_company_db("ACME") is None and storage.list_companies_db() == []


def test_watchlist_tolerates_null_ratios(data_dir):
    d = parse_screener_html("ACME", screener_page())
    d["ratios"] = None
    storage.save_company_db("ACME", d)
    assert [w["symbol"] for w in storage.list_companies_db()] == ["ACME"]


def test_notes_save_load_and_backup(data_dir):
    assert notes.load_thesis_state() == {"notes": {}}
    notes.save_thesis_state({"notes": {"TCS": {"tag": "Core", "text": "moat"}}})
    assert notes.load_thesis_state()["notes"]["TCS"]["tag"] == "Core"
    assert len(list((data_dir / "ARCHIVE" / "auto_backups").glob("fin_thesis_state_*.json"))) == 1


def test_corrupt_notes_file_is_preserved(data_dir):
    (data_dir / "fin_thesis_state.json").write_text("{not json", encoding="utf-8")
    assert notes.load_thesis_state() == {"notes": {}}
    kept = list(data_dir.glob("fin_thesis_state.corrupt-*.json"))
    assert len(kept) == 1 and kept[0].read_text() == "{not json"


# ---------- HTTP server ----------
@pytest.fixture
def live_server(data_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "port", 0)
    srv = server.make_server()
    monkeypatch.setattr(config.settings, "port", srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _req(port, method, path, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": host or f"127.0.0.1:{port}"}
    h.update(headers or {})
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw.decode("utf-8")


def test_static_files_served(live_server):
    st, body = _req(live_server, "GET", "/")
    assert st == 200 and '<script src="/static/app.js"></script>' in body
    assert _req(live_server, "GET", "/static/app.js")[0] == 200
    assert _req(live_server, "GET", "/static/app.css")[0] == 200
    assert _req(live_server, "GET", "/static/../config.py")[0] == 404


def test_api_rejects_foreign_host_and_origin(live_server):
    assert _req(live_server, "GET", "/api/watchlist", host="evil.example")[0] == 403
    st, _ = _req(live_server, "POST", "/api/thesis", body="{}",
                 headers={"Content-Type": "application/json", "Origin": "http://evil.example"})
    assert st == 403
    assert _req(live_server, "DELETE", "/api/company?symbol=X", host="evil.example")[0] == 403


def test_thesis_api(live_server):
    assert _req(live_server, "POST", "/api/thesis", body="{}", headers={"Content-Type": "text/plain"})[0] == 415
    assert _req(live_server, "POST", "/api/thesis", body='{"notes": []}',
                headers={"Content-Type": "application/json"})[0] == 400
    payload = json.dumps({"notes": {"HAL": {"tag": "Watch", "text": "defence"}}})
    assert _req(live_server, "POST", "/api/thesis", body=payload, headers={"Content-Type": "application/json"}) == (200, {"ok": True})
    assert _req(live_server, "GET", "/api/thesis")[1]["notes"]["HAL"]["text"] == "defence"


def test_analyze_uses_cache_and_respects_source(live_server, monkeypatch):
    calls = []

    def fake_screener(sym):
        calls.append(("screener", sym))
        return parse_screener_html(sym, screener_page())

    def fake_nse(sym):
        calls.append(("nse", sym))
        raise RuntimeError("NSE unavailable in test")

    monkeypatch.setattr(server, "fetch_screener_fundamentals", fake_screener)
    monkeypatch.setattr(server, "fetch_nse_xbrl_fundamentals", fake_nse)
    monkeypatch.setattr(server, "fetch_nse_pledge", lambda sym: {"pct": 0.0, "as_of": ""})

    st, d = _req(live_server, "GET", "/api/analyze?symbol=acme&source=screener")
    assert st == 200 and d["symbol"] == "ACME" and d["pledge"] == {"pct": 0.0, "as_of": ""}
    # Cached Screener copy is reused for "auto" and "screener" without another fetch
    assert _req(live_server, "GET", "/api/analyze?symbol=ACME&source=auto")[0] == 200
    assert _req(live_server, "GET", "/api/analyze?symbol=ACME&source=screener")[0] == 200
    assert calls == [("screener", "ACME")]
    # Asking for NSE explicitly tries NSE, and its error is reported
    st, err = _req(live_server, "GET", "/api/analyze?symbol=ACME&source=nse")
    assert st == 400 and "NSE unavailable" in err["error"]
    # "auto" refresh keeps the cached copy's source
    assert _req(live_server, "GET", "/api/analyze?symbol=ACME&source=auto&force=1")[0] == 200
    assert calls[-1] == ("screener", "ACME")
    assert [w["symbol"] for w in _req(live_server, "GET", "/api/watchlist")[1]] == ["ACME"]

    assert _req(live_server, "DELETE", "/api/company?symbol=ACME") == (200, {"ok": True, "symbol": "ACME"})
    assert _req(live_server, "GET", "/api/watchlist")[1] == []
    assert _req(live_server, "GET", "/api/analyze?symbol=")[0] == 400


def test_import_scan007_endpoint(live_server, data_dir):
    (data_dir / "scan007" / "signal_history.csv").write_text("symbol,status\nHAL,ACTIVE\n", encoding="utf-8")
    st, d = _req(live_server, "GET", "/api/import_scan007")
    assert st == 200 and d["symbols"] == ["HAL"] and Path(d["status"]["search_dirs"][0]).name == "scan007"
