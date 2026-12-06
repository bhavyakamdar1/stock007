"""Local HTTP server: serves the dashboard and the JSON API on 127.0.0.1 only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import parse_qs, urlparse

from .config import MAX_POST_BYTES, STATIC_DIR, settings
from .crosscheck import crosscheck_nse_vs_screener
from .notes import load_thesis_state, save_thesis_state
from .scan007 import find_scan007_symbols, scan007_status
from .sources.nse import fetch_nse_pledge, fetch_nse_xbrl_fundamentals
from .sources.screener import fetch_screener_fundamentals
from .analysis import analyze_company
from .storage import delete_company_db, list_companies_db, load_company_db, save_company_db
from .utils import _clean_symbol

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def allowed_hosts():
    return {f"{settings.host}:{settings.port}", f"localhost:{settings.port}"}


def allowed_origins():
    return {f"http://{h}" for h in allowed_hosts()}


def analyze_symbol(sym, force=False, source="nse", fallback="nse"):
    """
    Cached-or-fresh company data.
      source: "nse" | "screener" -> fetch from that source unless already cached from it
              "auto"             -> use the cached copy whatever its source; refresh keeps its source,
                                    nothing cached -> fetch from `fallback`
    """
    cached = load_company_db(sym)
    is_nse_cached = bool(cached) and "nse xbrl" in str(cached.get("source_mode", "")).lower()
    if cached and not force:
        if source == "auto" or (source == "nse" and is_nse_cached) or (source == "screener" and not is_nse_cached):
            return cached
    if source == "auto":
        source = ("nse" if is_nse_cached else "screener") if cached else fallback
    if source == "nse":
        fresh = fetch_nse_xbrl_fundamentals(sym)
    else:
        fresh = fetch_screener_fundamentals(sym)
        fresh["pledge"] = fetch_nse_pledge(fresh.get("symbol") or sym)
        fresh["analysis"] = analyze_company(fresh)
    save_company_db(fresh.get("symbol") or sym, fresh)
    return fresh


class FinHandler(BaseHTTPRequestHandler):
    server_version = "FinTerminal"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def _request_allowed(self):
        """
        Block other websites open in your browser from using this local server:
          - Host must be this app (stops DNS-rebinding pages from reading your data)
          - Origin, when the browser sends one, must be this app (stops cross-site writes)
        """
        host = str(self.headers.get("Host", "")).strip().lower()
        if host not in allowed_hosts():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in allowed_origins():
            return False
        return True

    def _symbol_param(self, qs):
        return _clean_symbol((qs.get("symbol") or [""])[0])

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in STATIC_FILES:
            fname, ctype = STATIC_FILES[u.path]
            try:
                self._send(200, (STATIC_DIR / fname).read_bytes(), ctype)
            except OSError:
                self._json(500, {"error": f"Missing static file {fname}"})
            return
        if not u.path.startswith("/api/"):
            self._json(404, {"error": "Not found"})
            return
        if not self._request_allowed():
            self._json(403, {"error": "Forbidden"})
            return
        qs = parse_qs(u.query)
        if u.path == "/api/watchlist":
            self._json(200, list_companies_db())
        elif u.path == "/api/thesis":
            self._json(200, load_thesis_state())
        elif u.path == "/api/import_scan007":
            self._json(200, {"symbols": find_scan007_symbols(), "status": scan007_status()})
        elif u.path == "/api/scan007_status":
            self._json(200, scan007_status())
        elif u.path == "/api/crosscheck":
            sym = self._symbol_param(qs)
            if not sym:
                self._json(400, {"error": "Symbol is required."})
                return
            try:
                self._json(200, crosscheck_nse_vs_screener(sym))
            except Exception as exc:
                self._json(400, {"error": str(exc)})
        elif u.path == "/api/analyze":
            sym = self._symbol_param(qs)
            if not sym:
                self._json(400, {"error": "Symbol is required."})
                return
            force = (qs.get("force") or ["0"])[0] == "1"
            source = (qs.get("source") or ["nse"])[0].strip().lower()
            if source not in ("nse", "screener", "auto"):
                source = "nse"
            fallback = (qs.get("fallback") or ["nse"])[0].strip().lower()
            if fallback not in ("nse", "screener"):
                fallback = "nse"
            try:
                self._json(200, analyze_symbol(sym, force=force, source=source, fallback=fallback))
            except Exception as exc:
                self._json(400, {"error": str(exc)})
        else:
            self._json(404, {"error": "Not found"})

    def _read_json_body(self):
        ctype = str(self.headers.get("Content-Type", "")).lower()
        if "application/json" not in ctype:
            return None, (415, "Content-Type must be application/json")
        try:
            n = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_POST_BYTES:
            return None, (413, "Request too large")
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            return json.loads(raw.decode("utf-8")), None
        except Exception as exc:
            return None, (400, f"Invalid JSON: {exc}")

    def do_POST(self):
        if not self._request_allowed():
            self._json(403, {"ok": False, "error": "Forbidden"})
            return
        if self.path != "/api/thesis":
            self._json(404, {"error": "Not found"})
            return
        parsed, err = self._read_json_body()
        if err:
            self._json(err[0], {"ok": False, "error": err[1]})
            return
        try:
            if not isinstance(parsed, dict) or not isinstance(parsed.get("notes", {}), dict):
                raise ValueError("Expected a JSON object with a 'notes' object")
            parsed.setdefault("notes", {})
            save_thesis_state(parsed)
            self._json(200, {"ok": True})
        except Exception as exc:
            self._json(400, {"ok": False, "error": str(exc)})

    def do_DELETE(self):
        if not self._request_allowed():
            self._json(403, {"ok": False, "error": "Forbidden"})
            return
        u = urlparse(self.path)
        if u.path != "/api/company":
            self._json(404, {"error": "Not found"})
            return
        sym = self._symbol_param(parse_qs(u.query))
        if not sym:
            self._json(400, {"ok": False, "error": "Symbol is required."})
            return
        delete_company_db(sym)
        self._json(200, {"ok": True, "symbol": sym})


def make_server():
    """Bind the server (raises OSError if the port is taken)."""
    return ThreadingHTTPServer((settings.host, settings.port), FinHandler)
