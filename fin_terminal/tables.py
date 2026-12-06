"""Helpers for the {"headers": [...], "rows": [[label, v1, v2, ...], ...]} table format used everywhere."""
from .utils import _to_float


def _find_row(table, keywords):
    for row in (table or {}).get("rows", []) or []:
        if not row:
            continue
        lbl = str(row[0]).lower()
        if any(k in lbl for k in keywords):
            return row
    return None


def _hdr_labels(table, skip_ttm=True):
    hdrs = (table or {}).get("headers") or []
    out = []
    for h in hdrs[1:]:
        s = str(h or "").strip()
        if not s or (skip_ttm and "ttm" in s.lower()):
            continue
        out.append(s)
    return out


def _series_map(table, keywords, skip_ttm=True):
    """{column label: float or None} for the first row matching keywords, in column order."""
    row = _find_row(table, keywords)
    hdrs = (table or {}).get("headers") or []
    out = {}
    if not row:
        return out
    for i in range(1, min(len(row), len(hdrs))):
        lbl = str(hdrs[i] or "").strip()
        if not lbl or (skip_ttm and "ttm" in lbl.lower()):
            continue
        out[lbl] = _to_float(row[i])
    return out
