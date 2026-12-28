import math
import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.formparsers import MultiPartParser

import document_service as docsvc
from ai_service import AIError
from chunking import Page, chunk_pages
from ratelimit import RateLimiter
from sessions import Session, SessionStore

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
MAX_FILES = 5
ALLOWED_EXTENSIONS = docsvc.SUPPORTED_EXTENSIONS
VALID_TONES = set(docsvc.TONE_INSTRUCTIONS)

MAX_UPLOAD_BODY = MAX_FILES * MAX_FILE_SIZE + 1024 * 1024
MAX_JSON_BODY = 64 * 1024
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "frontend"

# Starlette moves uploads over 1MB to a temp file by default. Allow for the largest
# accepted upload, so documents are never written to disk.
MultiPartParser.spool_max_size = MAX_UPLOAD_BODY

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
}

app = FastAPI(title="SmartDoc AI Backend", docs_url=None, redoc_url=None, openapi_url=None)

store = SessionStore(ttl_seconds=int(os.getenv("SESSION_TTL_SECONDS", "3600")))
limiter = RateLimiter(
    per_client=int(os.getenv("RATE_LIMIT_PER_MINUTE", "20")),
    total=int(os.getenv("RATE_LIMIT_TOTAL_PER_MINUTE", "120")),
)
daily_limiter = RateLimiter(
    per_client=int(os.getenv("RATE_LIMIT_PER_DAY", "100")),
    total=int(os.getenv("RATE_LIMIT_TOTAL_PER_DAY", "1000")),
    window=24 * 60 * 60,
)


def _reject(request: Request) -> JSONResponse | None:
    """Size and rate checks, made before the body is read. Every POST can cost AI calls."""
    if request.method != "POST":
        return None
    length = request.headers.get("content-length", "")
    if not length.isdecimal():
        return JSONResponse(status_code=411, content={"detail": "Content-Length is required."})
    if int(length) > (MAX_UPLOAD_BODY if request.url.path == "/api/sessions" else MAX_JSON_BODY):
        return JSONResponse(status_code=413, content={"detail": "The request is too large."})
    client = request.client.host if request.client else ""
    if wait := limiter.check(client):
        message = f"Too many requests. Try again in {wait} seconds."
    elif wait := daily_limiter.check(client):
        message = f"The daily limit has been reached. Try again in about {math.ceil(wait / 3600)} hour(s)."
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
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


@app.exception_handler(AIError)
async def ai_error_handler(_, exc: AIError):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class SummarizeRequest(BaseModel):
    tone: str = "executive"


def _require_session(session_id: str) -> Session:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found or expired. Upload your documents again.")
    return session


def _summarize(chunks, tone: str) -> dict:
    summary = docsvc.generate_summary(chunks, tone)
    return {"summary": summary, "takeaways": docsvc.extract_takeaways(summary)}


def _build_session(pages: list[Page], filenames: list[str], tone: str) -> tuple[Session, dict]:
    chunks = chunk_pages(pages)
    # Summarize before storing, so an AI failure leaves no orphan session behind.
    result = _summarize(chunks, tone)
    return store.create(chunks, filenames, result["summary"]), result


@app.post("/api/sessions")
async def create_session(files: list[UploadFile] = File(...), tone: str = Form("executive")):
    """Upload documents, index them in memory and return a summary in one request."""
    if tone not in VALID_TONES:
        raise HTTPException(status_code=400, detail=f"Invalid tone: {tone}")
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Upload between 1 and {MAX_FILES} files.")

    pages = []
    documents = []
    for f in files:
        name = f.filename or ""
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"Invalid file type: .{ext or '?'} ({name})")
        if (f.size or 0) > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail=f"{name} exceeds the 10MB limit.")
        content = await f.read()
        try:
            file_pages = await run_in_threadpool(docsvc.parse_document, content, name)
            docsvc.check_text_size(sum(len(p.text) for p in pages + file_pages))
        except docsvc.ExtractionError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not file_pages:
            raise HTTPException(
                status_code=422, detail=f"No readable text found in {name}. Scanned images are not supported."
            )
        pages.extend(file_pages)
        documents.append({
            "filename": name,
            "units": len(file_pages),  # PDF pages or Excel sheets; 1 for DOCX/RTF
            "words": sum(len(p.text.split()) for p in file_pages),
        })

    filenames = [f.filename for f in files]
    session, result = await run_in_threadpool(_build_session, pages, filenames, tone)
    return {
        "sessionId": session.id,
        "filenames": filenames,
        "documents": documents,
        "chunkCount": len(session.chunks),
        **result,
    }


@app.post("/api/sessions/{session_id}/ask")
async def ask(session_id: str, req: AskRequest):
    session = _require_session(session_id)
    return await run_in_threadpool(docsvc.answer_question, session.index, req.question, session.summary)


@app.post("/api/sessions/{session_id}/summarize")
async def resummarize(session_id: str, req: SummarizeRequest):
    session = _require_session(session_id)
    if req.tone not in VALID_TONES:
        raise HTTPException(status_code=400, detail=f"Invalid tone: {req.tone}")
    result = await run_in_threadpool(_summarize, session.chunks, req.tone)
    session.summary = result["summary"]
    return result


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str):
    store.delete(session_id)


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
