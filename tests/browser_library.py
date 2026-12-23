"""Run from project root with ffmpeg, Chrome, Playwright and Tesseract installed."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from playwright.sync_api import sync_playwright


class Server:
    process = None

    def stop(self):
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=10)

    def restart(self):
        self.stop()
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app:app",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            env={**os.environ, "PANTRY_DB": str(Path(folder) / "temporary.db")},
        )
        for _ in range(120):
            if self.process.poll() is not None:
                raise RuntimeError("Start failed")
            try:
                with urlopen(url + "/api/info", timeout=1):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("Start timeout")


with TemporaryDirectory() as folder:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    server = Server()
    try:
        server.restart()
        file = Path(folder) / "barcode.y4m"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-i",
                "static/samples/barcode.png",
                "-vf",
                "scale=600:300,pad=1280:720:340:210:white,format=yuv420p",
                "-frames:v",
                "1",
                str(file),
            ],
            check=True,
        )
        with sync_playwright() as p:
            b = p.chromium.launch(
                channel="chrome",
                args=[
                    "--use-fake-device-for-media-stream",
                    "--use-fake-ui-for-media-stream",
                    "--use-file-for-fake-video-capture=" + str(file),
                ],
            )
            t = b.new_page(
                viewport={"width": 390, "height": 844}, reduced_motion="reduce"
            )
            t.set_default_timeout(7000)
            errors = []
            t.on("pageerror", errors.append)
            t.on(
                "response",
                lambda r: (
                    print(r.url, r.status, flush=True) if "/api/" in r.url else None
                ),
            )
            t.goto(url)
            t.click("#cameraBtn")
            t.click("#activate")
            t.wait_for_selector("#scanner.running")
            t.wait_for_selector("text=Follow up on Nutella")
            assert t.evaluate('document.querySelector("video").srcObject===null')
            t.click("#cameraBtn")
            t.fill("#digits", "6222014352416")
            t.click("#checkCode")
            t.click(".answer [data-add]")
            assert t.input_value("[name=barcode]") == "6222014352416"
            t.fill("[name=name]", "Testing only rayeb")
            t.fill("#entry [name=brand]", "Lab")
            t.fill("[name=category]", "yogurts")
            t.click("#attach")
            with t.expect_file_chooser() as choose:
                t.click("#choose")
            choose.value.set_files("static/samples/barcode.png")
            t.wait_for_selector('#evidence:text("another barcode")')
            assert not t.input_value("[name=protein]")
            t.click("#attach")
            t.set_input_files("#photo", "static/samples/label.png")
            t.wait_for_selector("#evidence .facts")
            assert t.input_value("[name=protein]") == "11"
            t.check("[name=reviewed]")
            t.click("#save")
            t.wait_for_selector("text=Follow up on Testing only")
            server.restart()
            t.reload()
            t.fill("#q", "Lab Testing only rayeb")
            t.press("#q", "Enter")
            t.wait_for_selector("text=Follow up on Testing only")
            t.click("#libraryBtn")
            t.click("#mine [data-edit]")
            t.fill("[name=sugar]", "0")
            t.check("[name=reviewed]")
            t.click("#save")
            t.wait_for_selector(
                '#results .facts div:nth-child(2) strong:text-is("0 g")'
            )
            t.click("#results [data-edit]")
            t.once("dialog", lambda d: d.accept())
            t.click("#remove")
            t.wait_for_selector("text=479 products indexed")
            assert not errors, errors
            print("ok")
    finally:
        server.stop()
