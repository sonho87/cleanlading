"""CleanLading: web app. Files are checked in memory and never saved."""
import base64
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .reader import ReadError, page_images, read_pdf
from .rules import NAMES, check
from .sheets import read_excel

HERE = Path(__file__).resolve().parent
SAMPLES = HERE.parent / "samples"
MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 3

SAMPLE_INFO = {
    "3-several-mistakes": "Six mistakes",
    "2-weight-mismatch": "One weight difference",
    "4-excel-and-pdf": "Excel and PDF together",
    "1-clean": "All papers agree",
}

app = FastAPI(title="CleanLading", docs_url=None, redoc_url=None, openapi_url=None)
_pdf_lock = Lock()  # the PDF engine can only do one job at a time


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api") else "no-cache"
    return response


def run_check(files):
    """files: list of (file name, bytes)."""
    docs, shown, problems, skipped = {}, {}, [], []
    for name, data in files:
        try:
            if len(data) > MAX_BYTES:
                raise ReadError("This file is larger than 10 MB.")
            if data[:2] == b"PK" or data[:4] == b"\xd0\xcf\x11\xe0":
                papers, left_out = read_excel(data)
                skipped += [f"{sheet} ({name})" for sheet in left_out]
                papers = [(doc, {"table": table}) for doc, table in papers]
            else:
                with _pdf_lock:
                    doc = read_pdf(data)
                    images = [] if doc["kind"] in docs else page_images(data)
                papers = [(doc, {"pages": ["data:image/png;base64," + base64.b64encode(i).decode() for i in images]})]
        except ReadError as exc:
            problems.append({"file": name, "message": str(exc)})
            continue
        for doc, view in papers:
            kind = doc["kind"]
            if kind in docs:
                problems.append({"file": name, "message": f"There is already a {NAMES[kind].lower()}. Add one of each."})
                continue
            docs[kind] = doc
            shown[kind] = {"title": NAMES[kind], "file": name, **view}
    return {"documents": shown, "file_problems": problems, "skipped_sheets": skipped,
            "results": check(docs) if docs else []}


@app.get("/")
def home():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/samples")
def samples():
    return [{"id": key, "title": title} for key, title in SAMPLE_INFO.items()]


@app.get("/api/samples/{sample}")
def sample_check(sample: str):
    if sample not in SAMPLE_INFO:
        raise HTTPException(404, "Sample not found.")
    return run_check([(p.name, p.read_bytes()) for p in sorted((SAMPLES / sample).glob("*.*"))])


@app.post("/api/check")
def upload_check(files: list[UploadFile] = File()):
    if len(files) > MAX_FILES:
        raise HTTPException(400, "Add up to 3 files.")
    return run_check([(f.filename or "file", f.file.read(MAX_BYTES + 1)) for f in files])


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
