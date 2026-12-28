"""Add a missing product with photos, then check it as the owner, in a real browser.

python tests/browser_contribute.py [screenshot folder]. Uses temporary data and a stand-in for
the vision model, so it needs no GPU.
"""

import json
import os
import socket
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Thread
from urllib.request import urlopen

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
NEW = "9799999999914"  # Not an assigned product code
LABEL = ROOT / "static/samples/label.png"
BACK = Path(mkdtemp()) / "back.png"  # A drawn ingredient list, because unconfirmed lists are dropped
ANSWER = dict(
    name="Pistachio halva", local_name="حلاوة بالفستق", brand="Test Farm", quantity="350 g",
    category="Halva", ingredients="", contains="", column="40 g", serving="40 g", sodium="34 mg",
    salt="", energy_kcal=213, energy_kj=None, fat=10.4, saturated_fat=1.5, carbohydrate=23.4,
    sugars=21.6, fiber=0.4, protein=6,
)  # fmt: skip


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        pictures = len(body["messages"][0]["images"])
        answer = {**ANSWER, "ingredients": "Sesame, sugar, pistachio" if pictures == 3 else ""}
        time.sleep(1.2)
        reply = json.dumps({"message": {"content": json.dumps(answer)}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *_):
        pass


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(500)
        page.screenshot(path=SHOTS / f"{name}.png")


def fits(page, where):
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), where


def add(page, url):
    page.goto(url)
    page.fill("#q", NEW)
    page.press("#q", "Enter")
    page.wait_for_selector("[data-contribute='" + NEW + "']")
    shot(page, "missing")
    page.click("[data-contribute='" + NEW + "']")
    assert page.input_value("#addCode") == NEW
    page.select_option("#addCountry", "EG")
    expect(page.locator("#readPack")).to_be_disabled()
    page.set_input_files("[data-view=front]", ROOT / "static/pantry.webp")
    page.set_input_files("[data-view=panel]", LABEL)
    expect(page.locator("#readPack")).to_be_enabled()
    fits(page, "photos")
    shot(page, "photos")
    page.click("#readPack")
    page.wait_for_selector("#contribute.working")
    shot(page, "reading")
    page.wait_for_selector("#skipBack:not([hidden])")
    page.set_input_files("[data-view=back]", BACK)
    page.click("#readPack")
    page.wait_for_selector("#editor[open]")
    assert page.input_value("[name=name]") == "Pistachio halva"
    assert page.input_value("[name=sugar]") == "54"
    assert page.input_value("#entry [name=country]") == "EG"
    assert "Check these first" in page.inner_text("#evidence")
    assert page.locator("#entry .doubt").count()
    fits(page, "review")
    shot(page, "review")
    page.check("[name=reviewed]")
    page.click("#save")
    page.wait_for_selector(".product h2")
    assert "pistachio" in page.inner_text(".more").lower()
    expect(page.locator("#stage img")).to_have_js_property("complete", True)
    assert page.locator("#stage img").evaluate("e => e.naturalWidth") > 0
    fits(page, "product")
    shot(page, "added")
    page.goto(url)
    page.fill("#q", "pistachio halva")
    page.press("#q", "Enter")
    page.wait_for_selector(".item, .product h2")
    assert "Pistachio halva" in page.inner_text("#results")
    # A country filter must reach the public catalog as well.
    page.goto(url)
    page.click("#filtersBtn")
    page.select_option("#filters [name=country]", "EG")
    fits(page, "filters")
    shot(page, "filters")
    page.press("#q", "Enter")
    page.wait_for_selector(".item")
    assert page.locator(".item").count() > 1
    page.click("#libraryBtn")
    page.wait_for_selector("#given [data-amend]")
    shot(page, "given")


def oversee(page, url):
    page.goto(url)
    page.click("#adminLink")
    page.wait_for_selector("#rows [data-open]")
    page.wait_for_selector("#countries [data-country=EG]")
    assert "1 added by people" in page.inner_text("#totals")
    fits(page, "admin")
    shot(page, "admin")
    page.click("[data-country=FR]")
    page.wait_for_selector("text=Nothing matches")
    page.click("[data-country=EG]")
    page.click("#rows [data-open]")
    page.wait_for_selector("#record .big")
    fits(page, "admin entry")
    shot(page, "admin-entry")
    page.click("[data-change]")
    page.wait_for_selector("#editor[open]")
    page.fill("[name=quantity]", "400 g")
    page.check("[name=reviewed]")
    page.click("#save")
    page.wait_for_selector("#record[open]")
    assert "400 g" in page.inner_text("#record dl")
    page.click("[data-decide=hidden]")
    page.wait_for_selector(".state.hidden")
    page.click("#rows [data-open]")
    page.click("[data-decide=approved]")
    page.wait_for_selector(".state.approved")
    expect(page.locator("#record")).to_be_hidden()
    page.click("[data-source=catalog]")
    page.wait_for_selector("text=Most scanned first")
    expect(page.locator("#rows .line")).to_have_count(50)
    shot(page, "admin-catalog")
    page.click("#next")
    expect(page.locator("#rows .line")).to_have_count(100)
    page.click("[data-source=entries]")
    page.click("#rows [data-open^='" + NEW + "']")
    page.once("dialog", lambda d: d.accept())
    page.click("[data-erase]")
    page.wait_for_selector("text=Nothing matches")


drawn = Image.new("RGB", (1200, 500), "white")
ImageDraw.Draw(drawn).text(
    (60, 180), "Ingredients: Sesame, sugar, pistachio", fill="black", font=ImageFont.load_default(56)
)
drawn.save(BACK)

with TemporaryDirectory() as folder:
    model = HTTPServer(("127.0.0.1", 0), Model)
    Thread(target=model.serve_forever, daemon=True).start()
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env={**os.environ, "PANTRY_LOCAL": folder, "PANTRY_DB": folder + "/library.db",
             "PANTRY_CATALOG": str(ROOT / "local/catalog.sqlite3"),
             "PANTRY_VISION_URL": f"http://127.0.0.1:{model.server_port}"},
    )  # fmt: skip
    try:
        for _ in range(200):
            try:
                urlopen(url + "/api/info", timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            errors = []
            for width, height in ((390, 844), (1280, 820)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.set_default_timeout(9000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                if not SHOTS:
                    # Remote catalog thumbnails can tie up all browser connections during pagination.
                    page.route("**/api/photo/*/*", lambda route: route.abort())
                add(page, url)
                if SHOTS:
                    SHOTS = SHOTS.parent / "wide"
                oversee(page, url)
                page.close()
            assert not errors, errors
            print("ok")
    finally:
        server.terminate()
        server.wait(timeout=10)
