import math
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartParser

import document_service as docsvc
from ai_service import AIError
from chunking import Chunk, chunk_pages
from ratelimit import RateLimiter
from search import BM25Index

MAX_BODY = 4_500_000  # Vercel refuses larger requests
MAX_FILE_SIZE = 4 * 1024 * 1024  # leaves room for the rest of the upload request
ALLOWED_EXTENSIONS = docsvc.SUPPORTED_EXTENSIONS
VALID_TONES = set(docsvc.TONE_INSTRUCTIONS)
AI_PATHS = {"/api/summarize", "/api/ask"}

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "frontend"

# Starlette moves uploads over 1MB to a temp file by default. Allow for the largest
# accepted upload, so documents are never written to disk.
MultiPartParser.spool_max_size = MAX_BODY

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
}

app = FastAPI(title="SmartDoc AI Backend", docs_url=None, redoc_url=None, openapi_url=None)

limiter = RateLimiter(
    per_client=int(os.getenv("RATE_LIMIT_PER_MINUTE", "20")),
    total=int(os.getenv("RATE_LIMIT_TOTAL_PER_MINUTE", "120")),
)
daily_limiter = RateLimiter(
    per_client=int(os.getenv("RATE_LIMIT_PER_DAY", "100")),
    total=int(os.getenv("RATE_LIMIT_TOTAL_PER_DAY", "1000")),
    window=24 * 60 * 60,
)


def _client_address(request: Request) -> str:
    if os.getenv("VERCEL"):
        # Vercel overwrites this header, so visitors cannot fake it there.
        return request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return request.client.host if request.client else ""


def _reject(request: Request) -> JSONResponse | None:
    """Size and rate checks, made before the body is read. Every POST costs CPU time or AI calls."""
    if request.method != "POST":
        return None
    length = request.headers.get("content-length", "")
    if not length.isdecimal():
        return JSONResponse(status_code=411, content={"detail": "Content-Length is required."})
    if int(length) > MAX_BODY:
        return JSONResponse(status_code=413, content={"detail": "The request is too large."})
    client = _client_address(request)
    if wait := limiter.check(client):
        message = f"Too many requests. Try again in {wait} seconds."
    elif request.url.path in AI_PATHS and (wait := daily_limiter.check(client)):
        message = f"The daily limit has been reached. Try again in about {math.ceil((wait - 1) / 3600) or 1} hour(s)."
    else:
        return None
    return JSONResponse(status_code=429, content={"detail": message}, headers={"Retry-After": str(wait)})


@app.middleware("http")
async def guard(request: Request, call_next):
    response = _reject(request) or await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    path = request.url.path
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif path.endswith((".js", ".css")) and response.status_code == 200:
        # Built files have a content hash in their name.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        response.headers["Cache-Control"] = "no-cache"
    return response


app.add_middleware(GZipMiddleware, minimum_size=1000)
# Added last so that it wraps the guard: rejected requests get CORS headers too.
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:4200").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.exception_handler(AIError)
async def ai_error_handler(_, exc: AIError):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


def _error_page(request: Request, status: int) -> FileResponse | None:
    """The website's own error page. API callers get JSON instead."""
    page = FRONTEND_DIR / f"{status}.html"
    if request.url.path.startswith("/api/") or not page.is_file():
        return None
    return FileResponse(page, status_code=status, headers=SECURITY_HEADERS)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    return _error_page(request, exc.status_code) or await http_exception_handler(request, exc)


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, _):
    return _error_page(request, 500) or JSONResponse(
        status_code=500, content={"detail": "Something went wrong on our side. Please try again."},
        headers=SECURITY_HEADERS,
    )


class ChunkModel(BaseModel):
    filename: str = Field(max_length=255)
    location: str = Field(max_length=255)
    text: str = Field(max_length=2000)


class DocumentsRequest(BaseModel):
    """The server stores nothing: the browser sends back the passages it got from the upload."""

    chunks: list[ChunkModel] = Field(min_length=1, max_length=20_000)

    def to_chunks(self) -> list[Chunk]:
        # Overlapping passages repeat some text, so allow for that.
        if sum(len(c.text) for c in self.chunks) * 4 // 5 > docsvc.MAX_TEXT_CHARS:
            raise HTTPException(status_code=422, detail=docsvc.TOO_MUCH_TEXT)
        return [Chunk(i, c.filename, c.location, c.text) for i, c in enumerate(self.chunks)]


class SummarizeRequest(DocumentsRequest):
    tone: str = "executive"


class AskRequest(DocumentsRequest):
    question: str = Field(min_length=1, max_length=2000)
    summary: str = Field(default="", max_length=50_000)


@app.post("/api/documents")
async def read_document(file: UploadFile = File(...)):
    """Turn one file into searchable passages. Nothing is kept and no AI is called."""
    name = file.filename or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Invalid file type: .{ext or '?'} ({name})")
    if (file.size or 0) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail=f"{name} exceeds the 4 MB limit.")
    content = await file.read()
    try:
        pages = await run_in_threadpool(docsvc.parse_document, content, name)
    except docsvc.ExtractionError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if not pages:
        raise HTTPException(
            status_code=422, detail=f"No readable text found in {name}. Scanned images are not supported."
        )
    return {
        "document": {
            "filename": name,
            "units": len(pages),  # PDF pages or Excel sheets; 1 for DOCX/RTF
            "words": sum(len(p.text.split()) for p in pages),
        },
        "chunks": [{"filename": c.filename, "location": c.location, "text": c.text} for c in chunk_pages(pages)],
    }


def _summarize(chunks: list[Chunk], tone: str) -> dict:
    summary = docsvc.generate_summary(chunks, tone)
    return {"summary": summary, "takeaways": docsvc.extract_takeaways(summary)}


@app.post("/api/summarize")
async def summarize(req: SummarizeRequest):
    if req.tone not in VALID_TONES:
        raise HTTPException(status_code=400, detail=f"Invalid tone: {req.tone}")
    return await run_in_threadpool(_summarize, req.to_chunks(), req.tone)


def _answer(req: AskRequest) -> dict:
    return docsvc.answer_question(BM25Index(req.to_chunks()), req.question, req.summary)


@app.post("/api/ask")
async def ask(req: AskRequest):
    return await run_in_threadpool(_answer, req)


@app.get("/api/health")
async def health():
    return {"status": "ok"}


# The built website, when present (`npm run build`). Must come after the API routes.
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8081")),
        # Take the visitor's address from X-Forwarded-For only when a proxy on a private
        # network sets it, so visitors cannot fake theirs to dodge the rate limit.
        forwarded_allow_ips=os.getenv(
            "FORWARDED_ALLOW_IPS", "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
        ),
    )
