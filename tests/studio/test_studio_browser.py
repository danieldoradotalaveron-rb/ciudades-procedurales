"""Smoke test in a real browser: load the page and complete a round of proposals in the new-video wizard.
Needs playwright and a Chromium (``PAC_CHROMIUM`` or /snap/bin/chromium); skipped otherwise."""
import json
import os
import shutil
import threading
import time

import pytest

pw = pytest.importorskip("playwright.sync_api")
CHROMIUM = os.environ.get("PAC_CHROMIUM") or shutil.which("chromium") or ("/snap/bin/chromium" if os.path.exists("/snap/bin/chromium") else None)
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="no Chromium for playwright")


@pytest.fixture
def server(tmp_path, monkeypatch):
    import uvicorn
    from src.studio import drafts
    from src.studio.app import create_app
    hits = [{"name": f"Basílica {i}, Barcelona", "lat": 41.40 + i / 100, "lon": 2.17, "kind": "church", "country": "ES", "importance": 0.5}
            for i in range(8)]
    monkeypatch.setattr(drafts, "geocode_candidates", lambda q, n=5, **k: hits[:n])
    root = tmp_path / "scenes"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 30, "fps": 30, "width": 100, "height": 200}}))
    app = create_app(root)
    cfg = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    srv = uvicorn.Server(cfg)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.05)
    port = srv.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}", root
    srv.should_exit = True
    t.join(5)
    app.state.jobs.close()


def test_page_loads_and_a_wizard_round_completes(server):
    url, root = server
    with pw.sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROMIUM, headless=True, args=["--no-sandbox"])
        pg = b.new_page(viewport={"width": 1400, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url)
        pg.wait_for_selector("#scene option", state="attached")
        assert pg.inner_text("#scene").strip().startswith("demo")
        pg.wait_for_function("document.querySelector('#live').textContent === 'en vivo'")
        pg.click("#newvideo")
        pg.fill("#wslug", "smoke-draft")
        pg.fill("#wprompt", "una basílica en ruinas")
        pg.click("#wcreate")
        pg.wait_for_selector("#wbody:not([hidden])")
        pg.click("#wtabs button[data-s=place]")
        pg.click("#wmore")                                               # the round runs as a job; the page refreshes itself
        pg.wait_for_selector("#wcards .card", timeout=20000)
        assert pg.locator("#wcards .card").count() == 5
        pg.locator("#wcards [data-n]").first.click()
        pg.wait_for_function("document.querySelector('#wchoices').textContent.includes('Basílica')", timeout=10000)
        assert errors == []
        b.close()
    doc = json.loads((root / "_drafts" / "smoke-draft" / "draft.json").read_text())
    assert doc["choices"]["place"]["name"].startswith("Basílica")
