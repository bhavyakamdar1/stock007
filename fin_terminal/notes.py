"""Private research notes (thesis state) with atomic writes and daily backups."""
import datetime as dt
import json
import threading

from .config import settings
from .utils import _atomic_write_text


# ---------- Thesis State & Auto-Backup ----------
def load_thesis_state():
    p = settings.notes_path
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("notes", {})
                return d
            raise ValueError("notes file is not a JSON object")
        except Exception:
            # Never let a damaged file be silently replaced by an empty one on the next save:
            # keep a copy so the notes can be recovered (daily backups are in ARCHIVE/auto_backups).
            try:
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                p.replace(p.with_name(f"{p.stem}.corrupt-{stamp}.json"))
            except Exception:
                pass
    return {"notes": {}}


_THESIS_LOCK = threading.Lock()


def save_thesis_state(payload):
    text = json.dumps(payload, indent=2)
    with _THESIS_LOCK:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(settings.notes_path, text)
        try:
            bkp_dir = settings.backup_dir
            bkp_dir.mkdir(parents=True, exist_ok=True)
            day_tag = dt.date.today().strftime("%Y-%m-%d")
            _atomic_write_text(bkp_dir / f"fin_thesis_state_{day_tag}.json", text)
        except Exception:
            pass
