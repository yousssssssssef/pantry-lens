"""Local show host. The unmodified Nutri ASGI app handles every normal app route."""
import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from urllib.request import build_opener, ProxyHandler

import uvicorn
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse

HERE = Path(__file__).resolve().parent
APP = HERE.parents[2]
SAMPLES = HERE.parent / "samples"
PREP = SAMPLES / "photos"


def isolate(root):
    """Keep model caches, OCR compilation, uploads and shared entries off the project."""
    local = root / "local"
    local.mkdir()
    for path in [*APP.glob("*.py"), APP / "label.swift"]:
        shutil.copy2(path, root / path.name)
    for name in ("model", "static"):
        (root / name).symlink_to(APP / name, target_is_directory=True)
    shutil.copytree(APP / "data", root / "data")
    for name in ("catalog.sqlite3", "catalog-vectors.npy", "catalog-countries.sqlite3"):
        source = APP / "local" / name
        if source.exists():
            (local / name).symlink_to(source)
    worker = APP / "local/label-worker"
    if worker.exists():
        shutil.copy2(worker, local / worker.name)
    os.environ.update(
        PANTRY_CATALOG=str(local / "catalog.sqlite3"), PANTRY_LOCAL=str(local),
        PANTRY_DB=str(local / "demo.sqlite3"), PANTRY_HOSTS="",
        PANTRY_VISION_URL="http://127.0.0.1:11434", PANTRY_VISION_MODEL="qwen3.5:9b",
    )
    sys.path.insert(0, str(root))
    # Preload the supplied Open Food Facts contributor photographs for offline use.
    cache = local / "photo-cache"
    cache.mkdir()
    photos = {
        "6223000492161-front_en.16.jpg": PREP / "front.jpg",
        "6223000492161-nutrition_en.17.jpg": SAMPLES / "TODO nutrition panel.jpg",
        "6223000038512-front_en.4.jpg": PREP / "6223000038512-front.jpg",
        "6223000038512-ingredients_it.13.jpg": PREP / "6223000038512-back.jpg",
        "6223000038512-nutrition_en.6.jpg": SAMPLES / "Faragello nutrition panel.jpg",
    }
    for name, src in photos.items():
        if src.is_file():
            shutil.copyfile(src, cache / name)


def presentation(port):
    from app import app, POLICY
    stage = (APP / "static/index.html").read_text().replace(
        "<title>Nutri</title>",
        '<title>Nutri · Live</title><script src="/bridge.js"></script>'
    )
    paths = {"/bridge.js": HERE / "bridge.js", "/Nutri.html": HERE / "Nutri.html"}
    for n in ("01", "11", "12"):
        paths[f"/samples/{n}.png"] = next(SAMPLES.glob(f"{n} *.png"), None)
    deck_policy = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; font-src 'self' data:;"
        " style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:;"
        " media-src 'self' data: blob:; frame-ancestors 'self';"
        " base-uri 'none'; object-src 'none'; form-action 'none'"
    )

    async def serve(scope, receive, send):
        path = scope.get("path")
        if scope["type"] != "http" or (path != "/stage" and path not in paths):
            return await app(scope, receive, send)
        host = dict(scope["headers"]).get(b"host", b"").decode("latin1")
        is_deck = path == "/Nutri.html"
        headers = {
            "Content-Security-Policy": deck_policy if is_deck else POLICY,
            "Permissions-Policy": "camera=(self), microphone=()" if path == "/stage" else "camera=(), microphone=()",
            "X-Frame-Options": "SAMEORIGIN" if is_deck else "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "no-store",
        }
        if host not in (f"localhost:{port}", f"127.0.0.1:{port}") or scope["client"][0] != "127.0.0.1":
            response = PlainTextResponse("This presentation is local.", 403, headers)
        elif scope["method"] not in ("GET", "HEAD"):
            response = PlainTextResponse("Read only.", 405, headers)
        elif path == "/stage":
            response = HTMLResponse(stage, headers=headers)
        elif paths[path] and paths[path].is_file():
            response = FileResponse(paths[path], headers=headers)
        else:
            response = PlainTextResponse("File unavailable.", 404, headers)
        await response(scope, receive, send)
    return serve


def open_show(url):
    local = build_opener(ProxyHandler({}))
    for _ in range(100):
        try:
            with local.open(url, timeout=2) as r:
                if r.status == 200:
                    break
        except OSError:
            sleep(.15)
    else:
        print("Open the show manually at", url)
        return
    if subprocess.run(["open", "-a", "Google Chrome", url], stderr=subprocess.DEVNULL).returncode:
        subprocess.run(["open", url])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--headless", action="store_true", help="Print the stage URL without opening a browser")
    args = parser.parse_args()
    if not (APP / "local/catalog.sqlite3").is_file():
        sys.exit("The full local catalog is missing. Open Nutri.html for the offline show.")
    print("Preparing a fresh Nutri demo. Leave Terminal open. Control-C ends the demo and clears this library.")
    with TemporaryDirectory(prefix="nutri-show-") as directory, socket.socket() as sock:
        isolate(Path(directory))
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        show = presentation(port)
        url = f"http://127.0.0.1:{port}/stage"
        print("Nutri live show", url, flush=True)
        if not args.headless:
            Thread(target=open_show, args=(url,), daemon=True).start()
        config = uvicorn.Config(show, host="127.0.0.1", port=port, proxy_headers=False,
                                access_log=False, log_level="warning")
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
