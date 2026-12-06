"""Static-site publisher (GitHub Pages mode), fully offline."""
import json

from fin_terminal import publish
from fin_terminal.sources.screener import parse_screener_html

from conftest import screener_page


def test_watchlist_file(tmp_path):
    wl = tmp_path / "watchlist.txt"
    wl.write_text("# comment\ntcs\nHAL  # defence\nTCS\n", encoding="utf-8")
    assert publish.read_watchlist(wl) == ["TCS", "HAL"]
    assert publish.add_to_watchlist(wl, ["hal", "infy", ""]) == ["INFY"]
    assert publish.read_watchlist(wl) == ["TCS", "HAL", "INFY"]


def test_update_keeps_old_data_on_failure_and_builds_site(tmp_path):
    data, out = tmp_path / "data", tmp_path / "_site"

    def ok(sym, source="nse"):
        return parse_screener_html(sym, screener_page())

    def boom(sym, source="nse"):
        raise RuntimeError("blocked")

    assert publish.update_data(["ACME"], data, fetch=ok, pause_s=0, log=lambda *a: None) == {}
    # Fresh data is not refetched; a forced refetch that fails keeps the previous copy
    assert publish.update_data(["ACME"], data, fetch=boom, pause_s=0, log=lambda *a: None) == {}
    errs = publish.update_data(["ACME", "BETA"], data, fetch=boom, force=True, pause_s=0, log=lambda *a: None)
    assert set(errs) == {"ACME", "BETA"}
    assert (data / "companies" / "ACME.json").exists()

    st = publish.build_site(["ACME", "BETA"], data, out, errors=errs, repo="owner/repo")
    assert st["symbols"] == ["ACME"] and "BETA" in st["errors"]
    page = (out / "index.html").read_text()
    assert 'window.FIN_STATIC = {"repo": "owner/repo"}' in page and 'src="app.js"' in page
    idx = json.loads((out / "data" / "index.json").read_text())
    assert idx[0]["symbol"] == "ACME" and idx[0]["grade"]
    assert (out / "app.js").exists() and (out / ".nojekyll").exists()
