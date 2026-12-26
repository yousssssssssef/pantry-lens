"""End-to-end check in Chrome with a fake camera: python tests/browser_flow.py [screenshot folder]

Needs ffmpeg, Chrome and Playwright. Uses a temporary library, never the user's own.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
NEW = "9799999999914"  # Not an assigned product code


class Server:
    process = None

    def __init__(self, folder):
        self.folder = folder
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=10)

    def restart(self):
        self.stop()
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--port", str(self.port),
             "--log-level", "warning"],
            cwd=ROOT,
            env={**os.environ, "PANTRY_DB": str(Path(self.folder) / "library.db"),
                 "PANTRY_LOCAL": str(Path(self.folder) / "local"),
                 "PANTRY_CATALOG": str(ROOT / "local/catalog.sqlite3")},
        )
        for _ in range(200):
            if self.process.poll() is not None:
                raise RuntimeError("The server did not start.")
            try:
                with urlopen(self.url + "/api/info", timeout=1):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("The server start timed out.")


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(700)
        page.screenshot(path=SHOTS / f"{name}.png")


def fits(page, where):
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), where


def browse(page, url, tag):
    """Home, suggestions, product page, alternatives, comparison, lab and Back."""
    page.goto(url)
    page.wait_for_selector("text=products on this computer")
    fits(page, "home")
    shot(page, f"home-{tag}")
    page.fill("#q", "nutel")
    page.wait_for_selector("#suggest [role=option]")
    shot(page, f"suggest-{tag}")
    page.press("#q", "ArrowDown")
    page.press("#q", "Enter")
    page.wait_for_selector(".product h2")
    assert "nutella" in page.inner_text(".product h2").lower()
    page.fill("#q", "3017620422003")
    page.press("#q", "Enter")
    page.wait_for_selector("text=3017620422003")
    expect(page.locator("#stage img")).to_have_js_property("complete", True)
    assert page.locator("#stage img").evaluate("e => e.naturalWidth") > 0
    assert "milk" in page.inner_text(".more dl").lower()
    fits(page, "product")
    shot(page, f"product-{tag}")
    before = page.inner_text("#table")
    page.fill("#portion", "100")
    assert page.inner_text("#table") != before
    page.click("text=Less sugar")
    page.wait_for_selector(".list .item")
    fits(page, "alternatives")
    page.locator(".pin").nth(0).click()
    page.locator(".pin").nth(1).click()
    page.click("[data-compare]")
    page.wait_for_selector(".versus")
    fits(page, "comparison")
    shot(page, f"compare-{tag}")
    page.go_back()
    page.wait_for_selector(".product h2, .list .item")
    page.goto(url)
    page.click("#labBtn")
    page.fill("#q", "peanut butter")
    page.press("#q", "Enter")
    page.wait_for_selector(".ranks article")
    assert page.locator(".ranks article").count() == 4
    fits(page, "lab")
    shot(page, f"lab-{tag}")


def scan(page, url, tag):
    """The photo stays, the beam passes, then the answer opens."""
    page.goto(url)
    page.set_input_files("#photo", ROOT / "static/samples/label.png")
    page.wait_for_selector("#reading.scanning")
    start = time.monotonic()
    if SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=SHOTS / f"scanning-{tag}.png")
    page.wait_for_selector("#reading.done")
    assert time.monotonic() - start > 0.8
    page.wait_for_selector("#scan table")
    assert "392 kcal" in page.inner_text("#scan table")
    assert page.locator("#shot img").evaluate("e => e.decode().then(() => e.naturalWidth)") > 0
    fits(page, "label")
    shot(page, f"label-{tag}")


def library(page, server):
    """Fake camera to product, then save, reload, correct and delete a new product."""
    page.goto(server.url)
    page.click("#cameraBtn")
    page.wait_for_selector(".product h2")
    assert page.evaluate("document.querySelector('video').srcObject===null")
    page.fill("#q", NEW)
    page.press("#q", "Enter")
    page.click("[data-add='" + NEW + "']")
    assert page.input_value("[name=barcode]") == NEW
    page.fill("[name=name]", "Testing only rayeb")
    page.fill("#entry [name=brand]", "Lab")
    page.fill("#entry [name=category]", "yogurts")
    page.click("#attach")
    page.click("#scanner [data-close]")
    page.click("#attach")
    with page.expect_file_chooser() as choose:
        page.click("#choose")
    choose.value.set_files(ROOT / "static/samples/barcode.png")
    page.wait_for_selector("text=The photo shows another barcode")
    assert not page.input_value("[name=protein]")
    page.click("#attach")
    with page.expect_file_chooser() as choose:
        page.click("#choose")
    choose.value.set_files(ROOT / "static/samples/label.png")
    expect(page.locator("[name=protein]")).to_have_value("11")
    page.set_input_files("[data-pack=front]", ROOT / "static/samples/barcode.png")
    page.check("[name=reviewed]")
    page.click("#save")
    page.wait_for_selector("text=Includes your own photos")
    server.restart()
    page.goto(server.url)
    page.fill("#q", "Lab Testing only rayeb")
    page.press("#q", "Enter")
    page.locator(".item .open, .product h2").first.wait_for()
    page.click("#libraryBtn")
    page.click("#mine [data-edit]")
    page.fill("[name=sugar]", "0")
    page.check("[name=reviewed]")
    page.click("#save")
    page.wait_for_selector("text=Saved Testing only rayeb")
    assert "0 g" in page.locator("#table tr", has_text="Total sugars").inner_text()
    page.click("#results [data-edit]")
    page.once("dialog", lambda d: d.accept())
    page.click("#remove")
    page.wait_for_selector("text=Product removed")


with TemporaryDirectory() as folder:
    server = Server(folder)
    try:
        server.restart()
        video = Path(folder) / "barcode.y4m"
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-i", str(ROOT / "static/samples/barcode.png"),
             "-vf", "scale=600:300,pad=1280:720:340:210:white,format=yuv420p",
             "-frames:v", "1", str(video)],
            check=True,
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(
                channel="chrome",
                args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                      "--use-file-for-fake-video-capture=" + str(video)],
            )
            errors = []
            for tag, size in (("desktop", (1280, 820)), ("phone", (390, 844))):
                page = browser.new_page(viewport=dict(zip(("width", "height"), size)))
                page.set_default_timeout(9000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                browse(page, server.url, tag)
                scan(page, server.url, tag)
                page.close()
            page = browser.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
            page.set_default_timeout(9000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            library(page, server)
            assert not errors, errors
            print("ok")
    finally:
        server.stop()
