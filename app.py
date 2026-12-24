"""HTTP interface. One process, loopback by default.

phone.py adds a second HTTPS door for paired phones. Requests through it carry the
"pantry.remote" mark and need a session. Only the Mac may manage people and phones.
"""

import os
from contextlib import asynccontextmanager
from base64 import b64encode
from pathlib import Path
from threading import Lock, Thread
from typing import Annotated, Literal

import zxingcpp
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import online
from catalog import valid
from dialogue import respond
from library import Conflict, Label, Library
from nutrients import LIMITS, NUTRIENTS, levels, named_allergens
from online import fetch
from people import OWNER, People
from retrieval import ROOT, Index
from vision import MAX_BYTES, analyze, decode, thumbnail, warm

LOCAL = Path(os.getenv("PANTRY_LOCAL", ROOT / "local"))
catalog = Path(os.getenv("PANTRY_CATALOG", LOCAL / "catalog.sqlite3"))
if catalog.exists():
    # The frozen classroom sample stays a benchmark. Its rows are also in the full catalog.
    base = Index([], catalog)
else:
    base = Index()
library = Library(os.getenv("PANTRY_DB", LOCAL / "products.sqlite3"), base)
people = People(LOCAL / "people", library)
COOKIE = "__Host-lens"


def mine(request: Request):
    """The library of the person who sent this request."""
    try:
        return people.library(request.state.person["id"], library)
    except KeyError as exc:
        raise HTTPException(401, "Connect this phone first.") from exc


Mine = Annotated[Library, Depends(mine)]


@asynccontextmanager
async def lifespan(_):
    Thread(target=warm, daemon=True).start()
    if base.store:
        # Page the vectors and postings into memory before the first query.
        Thread(target=base.search, args=("chocolate milk",), daemon=True).start()
    yield


app = FastAPI(title="Pantry Lens", version="3.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1500)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    + [h for h in os.getenv("PANTRY_HOSTS", "").split(",") if h],
)
app.mount("/static", StaticFiles(directory=ROOT / "static"))
UPLOADS = ("/api/scan", "/api/decode")
POLICY = (
    "default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:;"
    " style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none';"
    " form-action 'self'"
)


def visitor(request):
    """Who is asking? None means that this request may only see the sign-in page."""
    if request.scope.get("pantry.remote"):
        return people.who(request.cookies.get(COOKIE))
    # Without the mark, only this computer is served, whatever address uvicorn listens on.
    if request.client and request.client.host in ("127.0.0.1", "::1", "testclient"):
        return {"id": OWNER, "name": "You"}
    return None


def public(path):
    return path in ("/", "/api/session") or path.startswith("/static/")


@app.middleware("http")
async def local_only(request: Request, call_next):
    path = request.url.path
    request.state.person = visitor(request)
    if request.state.person is None and not public(path):
        return JSONResponse({"detail": "Connect this phone first."}, 401)
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
            return JSONResponse({"detail": "Use the local app to submit requests."}, 403)
        upload = path in UPLOADS or path.endswith("/photo")
        limit = MAX_BYTES + 65536 if upload else 65536
        empty = request.method == "DELETE" and "transfer-encoding" not in request.headers
        size = request.headers.get("content-length", "0" if empty else "")
        if not size.isdigit() or len(size) > 12 or int(size) > limit:
            return JSONResponse({"detail": "Payload too large or missing length."}, 413)
    response = await call_next(request)
    if path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        response.headers["Cache-Control"] = "no-cache"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=()"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if path not in ("/docs", "/redoc"):
        response.headers["Content-Security-Policy"] = POLICY
    return response


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_sugar: float | None = Field(None, ge=0, allow_inf_nan=False)
    min_protein: float | None = Field(None, ge=0, allow_inf_nan=False)
    max_kcal: float | None = Field(None, ge=0, allow_inf_nan=False)
    brand: str = Field("", max_length=100)
    exclude: str = Field("", max_length=100)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(max_length=300)
    mode: Literal["smart", "hybrid", "bm25", "semantic"] = "smart"
    context: list[str] = Field(default_factory=list, max_length=10)
    filters: Filters = Field(default_factory=Filters)


def present(reply):
    """Add traffic lights and the allergens named in the ingredient text."""
    for row in reply["results"]:
        row["levels"] = levels(row)
        row["named"] = named_allergens(row.get("ingredients"))
    return reply


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")


@app.get("/api/info")
def info(shelf: Mine):
    index = shelf.active
    store = index.store
    return {
        "count": index.count,
        "local": len(index.rows) - len(base.rows),
        "version": 3,
        "source": "Open Food Facts",
        "model": "all-MiniLM-L6-v2",
        "catalog": "full" if store else "sample",
        "exported": store.meta["exported"] if store else None,
        "nutrients": {k: {"name": n, "unit": u, "max": m} for k, (n, u, m) in NUTRIENTS.items()},
        "limits": LIMITS,
    }


@app.post("/api/query")
def query(body: Query, shelf: Mine):
    return present(respond(shelf.active, **body.model_dump()))


@app.get("/api/suggest")
def suggest(q: str, shelf: Mine):
    """Search as you type. Completes the last word from the catalog vocabulary."""
    if len(q) > 100 or len(q.strip()) < 2 or q.strip().isdigit():
        return {"items": []}
    index = shelf.active
    text = index.store.complete(q) if index.store else q
    rows = index.search(text, "smart", k=6)
    keys = ("id", "name", "brand", "quantity", "photos", "nutriscore")
    return {"items": [{k: r[k] for k in keys} for r in rows]}


def upload(reader, file, *args):
    try:
        return reader(file.file.read(MAX_BYTES + 1), *args)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/scan")
def scan(shelf: Mine, file: UploadFile, mode: Literal["auto", "label"] = "auto"):
    """Read one photo and, in the same round trip, find the product it shows."""
    index = shelf.active
    result = upload(analyze, file, mode)
    result["product"] = result["matches"] = None
    if result["barcode"] and mode == "auto":
        result["product"] = present(respond(index, result["barcode"], "smart"))
    elif result["headline"] and mode == "auto":
        rows = index.search(result["headline"], "smart", k=6)
        result["matches"] = present({"results": rows})["results"]
    if result["fields"]:
        row = {**dict.fromkeys(NUTRIENTS), **result["fields"]}
        result["levels"] = levels(row)
    return result


@app.post("/api/decode")
def preview(file: UploadFile):
    return upload(decode, file)


registry_lock = Lock()
LIVE_LIMIT = 256


class Lookup(BaseModel):
    code: str = Field(pattern="^[0-9]{8,14}$")


@app.post("/api/lookup")
def lookup(body: Lookup, shelf: Mine):
    """Explicit remote access. Kept in memory for ID lookups, never in the search corpus."""
    code, index = body.code, shelf.active
    if not valid(code):
        raise HTTPException(422, "Invalid barcode.")
    if not index.lookup(code):
        try:
            row = fetch(code)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except (OSError, KeyError, TypeError, AttributeError) as e:
            raise HTTPException(
                503, "Live lookup unavailable. Try a label scan instead."
            ) from e
        if row is None:
            raise HTTPException(404, "No record found. Try a label scan.")
        with registry_lock:
            index = shelf.active
            live = [r for r in index.by_id.values() if r.get("live")]
            if len(live) >= LIVE_LIMIT:
                index.by_id.pop(live[0]["id"], None)
                index.codes.pop(live[0]["barcode"].zfill(14), None)
            if code.zfill(14) not in index.codes:
                index.by_id[row["id"]] = row
                index.codes[code.zfill(14)] = row
    return present(respond(index, code))


KINDS = Literal["front", "back", "panel"]


@app.get("/api/photo/{code}/{kind}")
def photo(code: str, kind: KINDS, shelf: Mine):
    """The user's own photo first, then the public contributor photo through a disk cache."""
    if not valid(code):
        raise HTTPException(404, "No photo.")
    path = shelf.photo(code, kind)
    if not path.exists():
        row = shelf.active.lookup(code)
        revision = row and row["photos"].get(kind)
        if not revision or revision == "own":
            raise HTTPException(404, "No photo.")
        try:
            path = online.photo(LOCAL / "photo-cache", code, revision)
        except (OSError, ValueError) as exc:
            raise HTTPException(404, "Photo unavailable.") from exc
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"}
    )


@app.post("/api/products/{code}/photo")
def attach(code: str, kind: KINDS, file: UploadFile, shelf: Mine):
    data = upload(thumbnail, file)
    with registry_lock:
        if not (row := shelf.active.lookup(code)) or not row.get("local"):
            raise HTTPException(404, "Save the product before adding a photo.")
        path = shelf.photo(code, kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        row["photos"][kind] = "own"
    return {"photos": row["photos"]}


@app.get("/api/products")
def products(shelf: Mine):
    snapshot = shelf.active
    return {
        "items": sorted(
            [r for r in snapshot.rows if r.get("local")],
            key=lambda r: r["updated"],
            reverse=True,
        ),
        "categories": snapshot.store.categories
        if snapshot.store
        else sorted({r["category"] for r in snapshot.rows if r["category"]}),
    }


def write(shelf, code, label, revision):
    with registry_lock:
        try:
            item = shelf.change(code, label, revision)
            return {"item": item, "count": shelf.active.count}
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc


@app.post("/api/products", status_code=201)
def create(label: Label, shelf: Mine):
    return write(shelf, label.barcode, label, None)


@app.put("/api/products/{code}")
def edit(code: str, label: Label, revision: str, shelf: Mine):
    return write(shelf, code, label, revision)


@app.delete("/api/products/{code}")
def remove(code: str, revision: str, shelf: Mine):
    return write(shelf, code, None, revision)


class Join(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=100)


@app.get("/api/session")
def session(request: Request):
    person = request.state.person
    return {
        "remote": bool(request.scope.get("pantry.remote")),
        "name": person["name"] if person else None,
        "owner": bool(person) and person["id"] == OWNER,
    }


@app.post("/api/session", status_code=201)
def join(body: Join, request: Request, response: Response):
    if not request.scope.get("pantry.remote"):
        raise HTTPException(400, "This Mac does not need a connection link.")
    token = people.join(body.token, request.headers.get("user-agent"))
    if not token:
        raise HTTPException(403, "This link was used or has expired. Create a new one on the Mac.")
    if old := request.cookies.get(COOKIE):
        people.leave(old)
    # The server ends a session after 90 idle days. The cookie only has to outlive that.
    response.set_cookie(
        COOKIE, token, max_age=400 * 86400, path="/", secure=True, httponly=True, samesite="strict"
    )
    return {"connected": True}


@app.delete("/api/session")
def leave(request: Request, response: Response):
    if token := request.cookies.get(COOKIE):
        people.leave(token)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"connected": False}


def mac_only(request: Request):
    if request.scope.get("pantry.remote") or request.state.person["id"] != OWNER:
        raise HTTPException(403, "Manage phones on the Mac.")
    return getattr(request.app.state, "phone", None)


Phone = Annotated[dict | None, Depends(mac_only)]


class Person(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=40)


@app.get("/api/people")
def everyone(phone: Phone):
    return {"on": bool(phone), "people": people.list()}


@app.post("/api/people", status_code=201)
def add_person(body: Person, phone: Phone):
    try:
        return {"id": people.add(body.name)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/api/people/{person}")
def remove_person(person: str, phone: Phone):
    try:
        with registry_lock:
            people.remove(person)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "This person is not in the list.") from exc
    return {"removed": True}


@app.post("/api/people/{person}/invite", status_code=201)
def invite(person: str, phone: Phone):
    if not phone:
        raise HTTPException(409, "Phone access is off.")
    try:
        token, expires = people.invite(person)
    except KeyError as exc:
        raise HTTPException(404, "This person is not in the list.") from exc
    # The token sits after "#", so a browser never sends it as part of an address.
    url = f"{phone['url']}/#join={token}"
    svg = zxingcpp.create_barcode(url, zxingcpp.BarcodeFormat.QRCode).to_svg()
    return {
        "url": url,
        "fallback": f"{phone['address']}/#join={token}",
        "expires": expires,
        "qr": "data:image/svg+xml;base64," + b64encode(svg.encode()).decode(),
    }


@app.delete("/api/phones/{phone_id}")
def disconnect(phone_id: str, phone: Phone):
    try:
        people.disconnect(phone_id)
    except KeyError as exc:
        raise HTTPException(404, "This phone is not connected.") from exc
    return {"removed": True}


@app.get("/api/certificate")
def certificate(phone: Phone):
    """The public half only. Phones install it to recognise this Mac."""
    if not phone:
        raise HTTPException(409, "Phone access is off.")
    return FileResponse(
        phone["certificate"], media_type="application/x-x509-ca-cert",
        filename="Pantry Lens certificate.crt",
    )
