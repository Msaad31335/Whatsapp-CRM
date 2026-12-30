"""Exercise the installed Chromium browser against a disposable local CRM instance.

Run from the repository root with: python tests/browser_smoke.py
Set BROWSER_PATH to an Edge, Chrome or Chromium executable if autodetection fails.
Pass --mobile to test the small-screen navigation and layout.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

from flask import request, send_file
from pypdf import PdfWriter
from werkzeug.serving import make_server, WSGIRequestHandler

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from accounts import create_user
from app import create_app
from core import db


class QuietRequests(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def find_browser():
    if configured := os.getenv("BROWSER_PATH"):
        if not Path(configured).is_file():
            raise FileNotFoundError(f"BROWSER_PATH does not exist: {configured}")
        return configured
    for executable in ("chromium", "chromium-browser", "google-chrome", "microsoft-edge"):
        if located := shutil.which(executable):
            return located
    candidates = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for root in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        if location := os.getenv(root):
            for relative in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                candidates.append(Path(location) / relative)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError("Set BROWSER_PATH to the full path of a Chromium, Chrome, or Edge executable.")


def run(mobile=False):
    browser_executable = find_browser()
    # All API writes, settings and browser cookies stay in the isolated test instance.
    os.environ["WHATSAPP_MODE"] = "outbox"
    os.environ.pop("OLLAMA_MODEL", None)
    with tempfile.TemporaryDirectory(prefix="skywave-ui-", ignore_cleanup_errors=True) as folder:
        directory = Path(folder)
        app = create_app({"DATABASE": str(directory / "test.sqlite3"), "DEMO": False,
                          "SECRET_KEY": os.urandom(32), "SESSION_COOKIE_SECURE": False})
        with app.app_context():
            create_user("Browser Manager", "browser@example.invalid", "admin", "isolated-test-password")
            db().commit()

        results = []
        completed = threading.Event()

        # Chromium on Windows clamps narrow top-level windows to ~500 CSS pixels.
        # Set the exact phone viewport in a same-origin frame in this test server only.
        @app.get("/__qa/mobile")
        def mobile_viewport():
            return '<!doctype html><iframe src="/" width="390" height="844" title="Mobile CRM"></iframe>'

        def append_browser_driver(response):
            if request.path == "/" and response.status_code == 200:
                page = response.get_data(as_text=True)
                response.set_data(page.replace("</body>", '<script defer src="/__qa/steps.js"></script></body>'))
                if mobile:
                    response.headers["X-Frame-Options"] = "SAMEORIGIN"
                    csp = response.headers["Content-Security-Policy"]
                    response.headers["Content-Security-Policy"] = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
            return response

        # Flask executes these callbacks in reverse, after the app sets its headers.
        app.after_request_funcs.setdefault(None, []).insert(0, append_browser_driver)

        @app.get("/__qa/steps.js")
        def steps():
            return send_file(PROJECT / "tests" / "browser_steps.js", mimetype="text/javascript")

        pdf = PdfWriter()
        pdf.add_blank_page(width=612, height=792)
        pdf.write(directory / "proposal.pdf")

        @app.get("/__qa/proposal.pdf")
        def sample_document():
            return send_file(directory / "proposal.pdf", mimetype="application/pdf")

        @app.post("/__qa/result")
        def result():
            results.append(json.loads(request.get_data()))
            completed.set()
            return "", 204

        server = make_server("127.0.0.1", 0, app, threaded=True, request_handler=QuietRequests)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        command = [browser_executable, "--headless=new", "--disable-background-networking",
                   "--disable-gpu", "--disable-sync", "--disable-extensions", "--no-first-run",
                   ("--window-size=660,980" if mobile else "--window-size=1400,920"), "--user-data-dir=" + str(directory / "profile"),
                   f"http://127.0.0.1:{server.server_port}/" + ("__qa/mobile" if mobile else "")]
        browser = None
        try:
            browser = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not completed.wait(90):
                raise RuntimeError("The browser did not complete the smoke test within 90 seconds.")
            for check in results[0]["checks"]:
                print("PASS", check)
            if mobile and results[0].get("viewport") != [390, 844]:
                raise RuntimeError(f"Unexpected mobile viewport {results[0].get('viewport')}")
            if "error" in results[0]:
                raise RuntimeError(results[0]["error"])
        finally:
            if browser and browser.poll() is None:
                browser.terminate()
                try:
                    browser.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mobile", action="store_true", help="Use the mobile viewport")
    run(parser.parse_args().mobile)
