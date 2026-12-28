import os

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import document_service as docsvc
from ai_service import AIError
from chunking import chunk_pages
from sessions import SessionStore

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
MAX_FILES = 5
ALLOWED_EXTENSIONS = docsvc.SUPPORTED_EXTENSIONS
VALID_TONES = set(docsvc.TONE_INSTRUCTIONS)

app = FastAPI(title="SmartDoc AI Backend")

origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:4200").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

store = SessionStore(ttl_seconds=int(os.getenv("SESSION_TTL_SECONDS", "3600")))


@app.exception_handler(AIError)
async def ai_error_handler(_, exc: AIError):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class SummarizeRequest(BaseModel):
    tone: str = "executive"


def _require_session(session_id: str):
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found or expired. Upload your documents again.")
    return session


def _summarize(chunks, tone: str) -> dict:
    summary = docsvc.generate_summary(chunks, tone)
    return {"summary": summary, "takeaways": docsvc.extract_takeaways(summary)}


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
        content = await f.read()
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail=f"{name} exceeds the 10MB limit.")
        try:
            file_pages = await run_in_threadpool(docsvc.parse_document, content, name)
        except docsvc.ExtractionError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if not file_pages:
            raise HTTPException(status_code=422, detail=f"No readable text found in {name}.")
        pages.extend(file_pages)
        documents.append({
            "filename": name,
            "units": len(file_pages),  # PDF pages or Excel sheets; 1 for DOCX/RTF
            "words": sum(len(p.text.split()) for p in file_pages),
        })

    chunks = chunk_pages(pages)
    # Summarize before storing, so an AI failure leaves no orphan session behind.
    result = await run_in_threadpool(_summarize, chunks, tone)
    filenames = [f.filename for f in files]
    session = store.create(chunks, filenames)
    return {
        "sessionId": session.id,
        "filenames": filenames,
        "documents": documents,
        "chunkCount": len(chunks),
        **result,
    }


@app.post("/api/sessions/{session_id}/ask")
async def ask(session_id: str, req: AskRequest):
    session = _require_session(session_id)
    return await run_in_threadpool(docsvc.answer_question, session.index, req.question)


@app.post("/api/sessions/{session_id}/summarize")
async def resummarize(session_id: str, req: SummarizeRequest):
    session = _require_session(session_id)
    if req.tone not in VALID_TONES:
        raise HTTPException(status_code=400, detail=f"Invalid tone: {req.tone}")
    return await run_in_threadpool(_summarize, session.chunks, req.tone)


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str):
    store.delete(session_id)


@app.get("/api/health")
async def health():
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8081)
