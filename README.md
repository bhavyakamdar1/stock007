# Fin Terminal

A local fundamental-analysis terminal for NSE-listed stocks. It is the research companion to the
**Scan 007** scanner: Scan 007 finds candidates, Fin Terminal checks whether the business behind them is sound.

It runs entirely on your computer (`http://127.0.0.1:8708`), keeps its own SQLite cache and private notes,
and opens in an app-style browser window.

> Not investment advice. For personal financial research only.

## Features

1. **On-demand analyzer** for any NSE symbol. Official **NSE XBRL** filings are used first, with **BSE XBRL** and
   **Screener.in** filling any gaps (quarters: NSE → BSE → Screener; years: NSE, backfilled from Screener up to 5 years).
   Screener.in can also be chosen as the main source (consolidated, with standalone as the fallback).
2. **5-pillar health score**: Growth, Profitability, Cash Quality, Balance Sheet and Valuation, with sector-aware
   benchmarks (banks/NBFCs, IT, FMCG, pharma, retail, capital-intensive, general).
3. **Automated red-flag scanner**: negative net worth, losses, weak cash conversion, leverage, interest cover,
   debt-funded cash burn, rising debtor days, margin compression, other-income reliance, unusual tax rate,
   falling promoter stake, promoter pledge, auditor/CFO resignation.
4. **Piotroski F-Score, DuPont ROE breakdown**, and a ratio library that shows each ratio's definition, formula,
   the calculation with actual numbers, and how to read it.
5. **Intrinsic value sandbox**: a 5-year DCF on free cash flow with scenario presets and a sensitivity matrix
   (justified P/B for lenders).
6. Quarterly, annual P&L, balance sheet, cash flow, working-capital ratios, shareholding tables and SVG charts.
7. **Corporate announcements** (NSE, then BSE) with keyword-based categories and order size compared with revenue.
8. **Peer comparison** across cached stocks, and a live **NSE vs Screener.in audit**.
9. Private research notes with daily auto-backups, JSON backup/restore, and one-click **Scan 007 import**.

## Quick start

Requires Python 3.9+.

```bash
pip install -r requirements.txt
```

```bash
python -m fin_terminal
```

`python run.py` does the same. The first run writes a double-click launcher into the project folder for your OS:
`Fin_Terminal_App.vbs` / `.bat` on Windows, `Fin_Terminal_App.command` on macOS, `fin_terminal_app.sh` on Linux.
The window opens in Edge, Chrome, Chromium or Brave app mode when one is installed, otherwise in your default browser.

### Options

| Flag | Environment variable | `fin_terminal_config.json` key | Default |
|---|---|---|---|
| `--port 8710` | `FIN_TERMINAL_PORT` | `port` | `8708` |
| `--data-dir PATH` | `FIN_TERMINAL_DATA_DIR` | (n/a) | the project folder |
| `--scan007-dir PATH` | `FIN_TERMINAL_SCAN007_DIR` | `scan007_dir` | data folder, then `../STOCK PIC` |
| `--no-browser` | | | open a window |
| `--no-launchers` | | | write launchers |

Flags win over environment variables, which win over the config file. The config file lives in the data folder;
copy `fin_terminal_config.example.json` to `fin_terminal_config.json` to use it. A relative `scan007_dir` is resolved
from the data folder. The server only ever listens on `127.0.0.1`.

## Scan 007 integration

Scan 007 is a separate project and is **not** part of this repository. Fin Terminal only reads these files from its folder:

| File | Used for |
|---|---|
| `signal_history.csv` | **Import Scan 007 Picks**: rows whose `status` is `ACTIVE` (columns `symbol`, `status`) |
| `nse_history.db` | Price / 52-week fallback when the NSE quote API is rate-limited (table `equity_bars`) |
| `ind_nifty500list.csv` | Sector fallback (columns `symbol` and `industry` or `sector`) |

If the import finds nothing, the message lists the folders that were searched. `GET /api/scan007_status` shows the same.

## Data files

Kept in the data folder and git-ignored:

- `fin_analysis.db`: cached company data. Scores are recomputed from the stored tables every time a stock is opened,
  so rule changes apply to old entries too. Remove a stock with the **×** next to it in the watchlist.
- `fin_thesis_state.json`: your notes. Every save also writes `ARCHIVE/auto_backups/fin_thesis_state_YYYY-MM-DD.json`.
  A damaged notes file is kept as `fin_thesis_state.corrupt-<time>.json` rather than overwritten.

## Project layout

```
fin_terminal/
  config.py           settings (flags > env > config file > defaults)
  launcher.py         CLI, desktop launchers, app window
  server.py           HTTP server + JSON API (host/origin checks)
  storage.py          SQLite cache
  notes.py            research notes + backups
  analysis.py         scoring, red flags, Piotroski, DuPont, ratios, DCF inputs
  crosscheck.py       NSE vs Screener audit
  scan007.py          read-only Scan 007 bridge
  tables.py, utils.py shared helpers
  sources/
    nse.py            NSE quote, filings, shareholding, pledge; source-priority merges
    bse.py            BSE XBRL quarterly results
    xbrl.py           Ind-AS XBRL parser
    screener.py       Screener.in scraper
    announcements.py  NSE/BSE announcements + classification
  static/             index.html, app.css, app.js (no build step)
tests/                offline tests (no network needed)
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/analyze?symbol=TCS&source=nse\|screener\|auto&force=1` | Cached or fresh analysis |
| GET | `/api/watchlist` | Cached stocks with score and peer metrics |
| DELETE | `/api/company?symbol=TCS` | Remove a stock from the cache |
| GET | `/api/crosscheck?symbol=TCS` | NSE vs Screener.in audit |
| GET/POST | `/api/thesis` | Read / replace research notes |
| GET | `/api/import_scan007`, `/api/scan007_status` | Scan 007 picks / where it looked |

API calls must come from the app itself: the `Host` header must be this server, and a browser `Origin`, when sent,
must be too. This blocks other websites and DNS-rebinding pages from reading or changing your data.

## Tests

```bash
pip install -r requirements-dev.txt
```

```bash
python -m pytest
```

The tests use synthetic Screener pages and XBRL filings, so they never touch the network.
