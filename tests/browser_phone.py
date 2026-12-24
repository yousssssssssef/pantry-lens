"""Pair a phone-sized browser over HTTPS: python tests/browser_phone.py [screenshot folder]

Everything stays on loopback in a temporary folder. The certificate is checked elsewhere, so
the browser is told to accept it.
"""

import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import zxingcpp
from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
MAC, PHONE = "8792", "8793"
NEW = "9799999999914"


def shot(page, name):
    if SHOTS:
        page.wait_for_timeout(500)
        page.screenshot(path=SHOTS / f"{name}.png")


def fits(page):
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")


def main():
    with TemporaryDirectory() as folder, sync_playwright() as p:
        env = dict(
            os.environ, PANTRY_LAN="127.0.0.1", PANTRY_PORT=MAC, PANTRY_PHONE_PORT=PHONE,
            PANTRY_LOCAL=folder, PANTRY_DB=folder + "/owner.db",
            PANTRY_CATALOG=str(ROOT / "local/catalog.sqlite3"),
        )  # fmt: skip
        server = subprocess.Popen([sys.executable, "phone.py"], cwd=ROOT, env=env)
        try:
            for _ in range(150):
                try:
                    urlopen(f"http://127.0.0.1:{MAC}/api/info", timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.1)
            browser = p.chromium.launch(
                channel="chrome", args=["--host-resolver-rules=MAP *.local 127.0.0.1",
                "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
            )  # fmt: skip
            errors = []
            mac = browser.new_page(viewport={"width": 1280, "height": 820})
            mac.on("pageerror", lambda e: errors.append(str(e)))
            mac.goto(f"http://127.0.0.1:{MAC}")
            mac.click("#phonesBtn")
            mac.fill("#addPerson input", "Aya")
            mac.click("#addPerson button")
            expect(mac.locator("#code img")).to_be_visible()
            shot(mac, "phones-desktop")
            picture = Path(folder) / "code.png"
            mac.locator("#code img").screenshot(path=picture)
            link = zxingcpp.read_barcode(Image.open(picture)).text
            assert link.startswith("https://") and "#join=" in link

            context = browser.new_context(
                ignore_https_errors=True, viewport={"width": 390, "height": 844},
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X)",
            )  # fmt: skip
            phone = context.new_page()
            phone.on("pageerror", lambda e: errors.append(str(e)))
            phone.goto(link.split("#")[0])
            expect(phone.locator("#joinText")).to_contain_text("On the Mac")
            expect(phone.locator("main")).to_be_hidden()
            phone.goto("about:blank")
            phone.goto(link)
            expect(phone.locator("#connect")).to_be_visible()
            assert "join" not in phone.url
            fits(phone)
            shot(phone, "connect-phone")
            phone.click("#connect")
            expect(phone.locator("#count")).to_contain_text("the connected Mac")
            fits(phone)
            shot(phone, "home-connected-phone")
            expect(mac.locator("#code")).to_be_hidden(timeout=8000)
            expect(mac.locator("[data-phone]")).to_have_count(1)

            # Camera needs a secure context, which the HTTPS door provides.
            assert phone.evaluate("isSecureContext && !!navigator.mediaDevices")
            phone.set_input_files("#photo", ROOT / "static/samples/barcode.png")
            expect(phone.locator(".product h2")).to_contain_text("Nutella", timeout=15000)
            made = phone.evaluate(
                """async code => (await fetch('/api/products', {method:'POST',
                headers:{'Content-Type':'application/json'}, body: JSON.stringify({barcode:code,
                name:'Aya jam', basis:'100g', sugar:40, reviewed:true})})).status""",
                NEW,
            )
            assert made == 201
            phone.click("#libraryBtn")
            expect(phone.locator("#mine")).to_contain_text("Aya jam")
            expect(phone.locator("#libraryNote")).to_contain_text("Aya")
            mac.click("#phones [data-close]")
            mac.click("#libraryBtn")
            expect(mac.locator("#mine")).to_contain_text("Scan a new barcode")
            mac.click("#library [data-close]")

            mac.click("#phonesBtn")
            mac.click("[data-phone]")
            expect(mac.locator("[data-phone]")).to_have_count(0)
            phone.click("#library [data-close]")
            phone.fill("#q", "jam")
            phone.press("#q", "Enter")
            expect(phone.locator("#join")).to_be_visible()
            expect(phone.locator("main")).to_be_hidden()
            assert not errors, errors
            browser.close()
        finally:
            server.terminate()
            assert server.wait(timeout=15) == 0
    print("ok")


main()
