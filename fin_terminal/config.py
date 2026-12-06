"""
Runtime settings for Fin Terminal.

Every setting can come from (highest priority first):
  1. command-line flags          (python -m fin_terminal --port 8710 --scan007-dir "D:/STOCK PIC")
  2. environment variables       (FIN_TERMINAL_PORT, FIN_TERMINAL_DATA_DIR, FIN_TERMINAL_SCAN007_DIR)
  3. fin_terminal_config.json    (in the data folder: {"port": 8708, "scan007_dir": "D:/STOCK PIC"})
  4. the defaults below
"""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_DIR / "static"

DEFAULT_HOST = "127.0.0.1"  # never listen on other interfaces: the API has no login
DEFAULT_PORT = 8708
CONFIG_FILE_NAME = "fin_terminal_config.json"
MAX_POST_BYTES = 5 * 1024 * 1024

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    data_dir: Path = field(default_factory=lambda: PROJECT_ROOT)
    # Folder holding Scan 007's signal_history.csv / nse_history.db / ind_nifty500list.csv.
    # None = look next to the data folder, then in ../STOCK PIC (the original layout).
    scan007_dir: Path = None

    @property
    def db_path(self):
        return self.data_dir / "fin_analysis.db"

    @property
    def notes_path(self):
        return self.data_dir / "fin_thesis_state.json"

    @property
    def backup_dir(self):
        return self.data_dir / "ARCHIVE" / "auto_backups"

    def scan007_dirs(self):
        if self.scan007_dir is not None:
            return [Path(self.scan007_dir)]
        return [self.data_dir, self.data_dir.parent / "STOCK PIC"]

    def scan007_file(self, name):
        """First existing copy of a Scan 007 file, or None."""
        for d in self.scan007_dirs():
            p = Path(d) / name
            if p.exists():
                return p
        return None


settings = Settings()


def _read_config_file(data_dir):
    p = Path(data_dir) / CONFIG_FILE_NAME
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def configure(port=None, data_dir=None, scan007_dir=None, environ=None):
    """Resolve settings from flags > environment > config file > defaults and install them globally."""
    env = os.environ if environ is None else environ
    ddir = data_dir or env.get("FIN_TERMINAL_DATA_DIR") or PROJECT_ROOT
    ddir = Path(ddir).expanduser().resolve()
    cfg = _read_config_file(ddir)

    port_v = port or env.get("FIN_TERMINAL_PORT") or cfg.get("port") or DEFAULT_PORT
    try:
        port_v = int(port_v)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid port: {port_v!r}")
    if not 1 <= port_v <= 65535:
        raise ValueError(f"Port out of range: {port_v}")

    s07 = scan007_dir or env.get("FIN_TERMINAL_SCAN007_DIR") or cfg.get("scan007_dir")
    s07 = Path(s07).expanduser() if s07 else None
    if s07 is not None and not s07.is_absolute():
        s07 = (ddir / s07).resolve()

    settings.port = port_v
    settings.data_dir = ddir
    settings.scan007_dir = s07
    return settings
