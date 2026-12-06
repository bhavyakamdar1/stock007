"""Command-line entry point, desktop launchers and the app-style browser window (Windows, macOS, Linux)."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import webbrowser

from . import __version__
from .config import PROJECT_ROOT, configure, settings
from .server import make_server
from .storage import _open_db


def _write_text(path, text, executable=False):
    try:
        path.write_text(text, encoding="utf-8", newline="")
        if executable:
            path.chmod(0o755)
    except Exception:
        pass


def ensure_launchers(base_dir=PROJECT_ROOT):
    """
    Write double-click launchers for this computer's OS into the project folder.
    They run `python -m fin_terminal` with the same interpreter that is running now.
    """
    py_exe = Path(sys.executable).resolve()
    if os.name == "nt":
        pyw_exe = py_exe.with_name("pythonw.exe")
        runner = pyw_exe if pyw_exe.exists() else py_exe
        _write_text(base_dir / "Fin_Terminal_App.vbs", (
            'Set sh = CreateObject("WScript.Shell")\r\n'
            f'sh.CurrentDirectory = "{base_dir}"\r\n'
            f'sh.Run """{runner}"" -m fin_terminal --app", 0, False\r\n'
        ))
        _write_text(base_dir / "Fin_Terminal_App.bat", (
            "@echo off\r\n"
            'cd /d "%~dp0"\r\n'
            f'start "" "{runner}" -m fin_terminal --app\r\n'
        ))
    else:
        script = (
            "#!/bin/sh\n"
            f'cd "{base_dir}" || exit 1\n'
            f'exec "{py_exe}" -m fin_terminal --app "$@"\n'
        )
        name = "Fin_Terminal_App.command" if sys.platform == "darwin" else "fin_terminal_app.sh"
        _write_text(base_dir / name, script, executable=True)


def _app_browser_candidates():
    """Chromium-family browsers that support --app=URL (a window without tabs or address bar)."""
    if os.name == "nt":
        return [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        ]
    if sys.platform == "darwin":
        apps = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"]
        out = []
        for app in apps:
            for root in ("/Applications", os.path.expanduser("~/Applications")):
                out.append(f"{root}/{app}.app/Contents/MacOS/{app}")
        return out
    names = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"]
    return [p for p in (shutil.which(n) for n in names) if p]


def open_app_window(url):
    for exe in _app_browser_candidates():
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", "--start-maximized"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def parse_args(argv=None):
    p = argparse.ArgumentParser(prog="fin_terminal", description="Fin Terminal - local fundamental analysis terminal for NSE stocks.")
    p.add_argument("--port", type=int, help="Port to serve on (default 8708)")
    p.add_argument("--data-dir", help="Folder for the cache DB, notes and backups (default: the project folder)")
    p.add_argument("--scan007-dir", help="Folder of the Scan 007 scanner (signal_history.csv, nse_history.db, ind_nifty500list.csv)")
    p.add_argument("--no-browser", action="store_true", help="Start the server without opening a window")
    p.add_argument("--no-launchers", action="store_true", help="Do not write the double-click launcher files")
    p.add_argument("--app", action="store_true", help=argparse.SUPPRESS)  # used by the generated launchers
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    configure(port=args.port, data_dir=args.data_dir, scan007_dir=args.scan007_dir)
    if not args.no_launchers:
        ensure_launchers()
    _open_db().close()
    url = f"http://{settings.host}:{settings.port}/"
    try:
        server = make_server()
    except OSError:
        # Already running (or the port is taken): just open a window to the running instance
        print(f"Fin Terminal already running at {url} - opening it.", flush=True)
        if not args.no_browser:
            open_app_window(url)
        return 0
    if not args.no_browser:
        threading.Timer(0.25, lambda: open_app_window(url)).start()
    print(f"Fin Terminal {__version__} running at {url}  (data: {settings.data_dir})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
