from threading import Lock
import os
from library import Library, Label, Conflict
from typing import Literal

from fastapi import FastAPI, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from catalog import valid
from dialogue import respond
from online import fetch
from retrieval import ROOT, Index
from vision import MAX_BYTES, analyze, decode

app = FastAPI(title="Pantry Lens", version="2.0")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
app.mount("/static", StaticFiles(directory=ROOT / "static"))
library = Library(os.getenv("PANTRY_DB", ROOT / "local" / "products.sqlite3"), Index())
index = library.active


@app.middleware("http")
async def local_only(request: Request, call_next):
    from fastapi.responses import JSONResponse

    if request.method not in ("GET", "HEAD") and request.headers.get("origin") not in (
        None,
        str(request.base_url).rstrip("/"),
    ):
        return JSONResponse({"detail": "Use the local app to submit requests."}, 403)
    if request.method not in ("GET", "HEAD"):
        limit = (
            MAX_BYTES + 65536
            if request.url.path in ("/api/scan", "/api/decode")
            else 65536
        )
        size = request.headers.get(
            "content-length",
            "0"
            if request.method == "DELETE" and "transfer-encoding" not in request.headers
            else "",
        )
        if not size.isdigit() or len(size) > 12 or int(size) > limit:
            return JSONResponse({"detail": "Payload too large or missing length."}, 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = (
        "no-store" if request.url.path.startswith("/api/") else "no-cache"
    )
    response.headers["Permissions-Policy"] = "camera=(self), microphone=()"
    response.headers["X-Frame-Options"] = "DENY"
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


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")


@app.get("/api/info")
def info():
    return {
        "count": len(index.rows),
        "local": len(index.rows) - len(library.base.rows),
        "version": 2,
        "source": "Open Food Facts",
        "model": "all-MiniLM-L6-v2",
    }


@app.post("/api/query")
def query(body: Query):
    return respond(index, **body.model_dump())


@app.post("/api/scan")
def scan(file: UploadFile):
    try:
        return analyze(file.file.read(MAX_BYTES + 1))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


registry_lock = Lock()


class Lookup(BaseModel):
    code: str = Field(pattern="^[0-9]{8,14}$")


@app.post("/api/lookup")
def lookup(body: Lookup):
    """Explicit remote access. Add only to the temporary ID registry, never the search corpus."""
    code = body.code
    if not valid(code):
        raise HTTPException(422, "Invalid barcode.")
    if code.zfill(14) not in index.codes:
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
            if code.zfill(14) in index.codes:
                return respond(index, code)
            if len(index.by_id) - len(index.rows) >= 256:
                raise HTTPException(
                    409, "Restart the local service to clear its live record cache."
                )
            index.by_id[row["id"]] = row
            index.codes[code.zfill(14)] = row
    return respond(index, code)


@app.post("/api/decode")
def preview(file: UploadFile):
    try:
        return decode(file.file.read(MAX_BYTES + 1))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/products")
def products():
    snapshot = index
    return {
        "items": sorted(
            [r for r in snapshot.rows if r.get("local")],
            key=lambda r: r["updated"],
            reverse=True,
        ),
        "categories": sorted({r["category"] for r in snapshot.rows if r["category"]}),
    }


def write(code, label, revision):
    global index
    with registry_lock:
        try:
            item = library.change(code, label, revision)
            index = library.active
            return {"item": item, "count": len(index.rows)}
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc


@app.post("/api/products", status_code=201)
def create(label: Label):
    return write(label.barcode, label, None)


@app.put("/api/products/{code}")
def edit(code: str, label: Label, revision: str):
    return write(code, label, revision)


@app.delete("/api/products/{code}")
def remove(code: str, revision: str):
    return write(code, None, revision)
