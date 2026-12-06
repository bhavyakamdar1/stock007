"""Small parsing / file helpers shared by every module."""
import datetime as dt
import html as _html
import math
import os
from pathlib import Path
import re


def _clean_text(s):
    if not s:
        return ""
    txt = re.sub(r"<[^>]+>", " ", str(s))
    txt = re.sub(r"\[\d+\]", "", txt)
    return _html.unescape(re.sub(r"\s+", " ", txt)).strip()


def _to_float(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in ("-", "--", "N/A", "NA", "None"):
        return None
    s = s.replace(",", "").replace("₹", "").replace("%", "").replace("Cr.", "").strip()
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_any_date(val):
    s = str(val or "").strip()
    if not s:
        return None
    # Try the whole string first, then without any time part ("31-Mar-2024 17:30:00", "2024-03-31T00:00:00")
    candidates = [s]
    head = re.split(r"[\sT]", s, maxsplit=1)[0].strip()
    if head and head != s:
        candidates.append(head)
    for cand in candidates:
        for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%B-%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y"):
            try:
                return dt.datetime.strptime(cand, fmt).date()
            except ValueError:
                pass
    return None


def _cagr_pct(v_old, v_new, yrs):
    if v_old is None or v_new is None or v_old <= 0 or v_new <= 0 or yrs <= 0:
        return None
    return round(((v_new / v_old) ** (1.0 / yrs) - 1.0) * 100.0, 1)


def _label_to_end_date(lbl):
    """Convert Screener header like 'Mar 2024' or 'Dec 2023' to ISO end date '2024-03-31'."""
    s = str(lbl or "").strip()
    if not s or "ttm" in s.lower():
        return None
    for fmt in ("%b %Y", "%B %Y"):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            # Last day of that month
            nxt = dt.date(d.year + (1 if d.month == 12 else 0), (d.month % 12) + 1, 1)
            return (nxt - dt.timedelta(days=1)).isoformat()
        except ValueError:
            pass
    return None


def _atomic_write_text(path, text):
    """Write to a temp file and swap it in, so a crash mid-write never leaves a half-written file."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _clean_symbol(raw):
    return re.sub(r"[^A-Z0-9&_-]", "", str(raw or "").strip().upper())
