"""Real browser integration through the loopback W3C WebDriver endpoint."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import URLError

from examples.make_fixtures import write_delivery


@unittest.skipUnless(os.getenv("BLENDRECEIPT_TEST_BROWSER") == "1", "opt-in headless Chrome test")
class BrowserReceipt(unittest.TestCase):
    def test_keyboard_filters_a_real_offline_receipt(self):
        driver = shutil.which("chromedriver")
        self.assertIsNotNone(driver, "chromedriver is required when the browser gate is enabled")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "delivery"
            write_delivery(source, missing=("scenes/textures/albedo.ppm",))
            html = root / "receipt.html"
            result = subprocess.run([sys.executable, "-m", "blendreceipt", "verify", str(source),
                                     "--html", str(html), "--lang", "zh-CN"], capture_output=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            process = subprocess.Popen([driver, f"--port={port}"], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
            def request(method, url, payload=None, *, timeout=12):
                data = json.dumps(payload).encode() if payload is not None else None
                req = Request(f"http://127.0.0.1:{port}{url}", data=data, method=method,
                              headers={"Content-Type": "application/json"})
                with urlopen(req, timeout=timeout) as response:
                    return json.load(response)["value"]

            sid = None
            try:
                for _ in range(80):
                    try:
                        request("GET", "/status")
                        break
                    except URLError:
                        time.sleep(0.1)
                options = {"args": ["--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
                                    "--disable-background-networking", "--no-first-run"]}
                sid = request("POST", "/session", {"capabilities": {"alwaysMatch": {
                    "browserName": "chrome", "goog:chromeOptions": options}}}, timeout=90)["sessionId"]
                session = f"/session/{sid}"
                request("POST", session + "/url", {"url": html.as_uri()})
                def script(js, *args):
                    return request("POST", session + "/execute/sync", {"script": js, "args": list(args)})
                self.assertEqual(script("return document.documentElement.lang"), "zh-CN")
                selector = request("POST", session + "/element",
                                   {"using": "css selector", "value": "#status-filter"})
                element = next(iter(selector.values()))
                # Use the report's real controls, then type into its search field via WebDriver.
                request("POST", session + f"/element/{element}/click", {})
                script("let x=document.querySelector('#status-filter'); x.value='missing'; "
                       "x.dispatchEvent(new Event('change',{bubbles:true}));")
                self.assertEqual(script("return Array.from(document.querySelectorAll('tr[data-status]'))"
                                        ".filter(e=>e.getClientRects().length).map(e=>e.dataset.status)"),
                                 ["missing"])
                search = request("POST", session + "/element",
                                 {"using": "css selector", "value": "#search-filter"})
                el = next(iter(search.values()))
                request("POST", session + f"/element/{el}/value", {"text": "unmatched-example"})
                visible = "return Array.from(document.querySelectorAll('tr[data-status]')).some(e=>e.getClientRects().length)"
                deadline = time.monotonic() + 5
                while script(visible) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(script(visible))
                self.assertTrue(script("return document.querySelector('#filter-count').textContent.length>0"))
            finally:
                try:
                    if sid:
                        request("DELETE", "/session/" + sid)
                finally:
                    process.terminate()
                    process.wait(timeout=10)
