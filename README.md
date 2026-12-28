# SmartDoc AI

[![CI](https://github.com/Sly1777/AI-DOC-ANALYZER/actions/workflows/ci.yml/badge.svg)](https://github.com/Sly1777/AI-DOC-ANALYZER/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Upload PDF, Word, Excel or RTF files, get a summary and key takeaways, then chat with your documents. Every answer comes with **real sources** (file, page or sheet, and the quoted passage).

## Features
- **Whole-document summaries.** Long documents are summarized in parts and combined, so nothing past the first few pages is ignored.
- **Retrieval-based Q&A.** Documents are split into chunks and ranked with BM25. Only the relevant chunks go to the AI, so there is no document length limit.
- **Citations.** Answers link to `report.pdf, p. 4` or `budget.xlsx, sheet Q3` with the quoted passage.
- **Honest "not found".** If nothing relevant is in your documents, the app says so instead of guessing, and makes no AI call.
- **Private by design.** Documents live in server memory for a limited session (default 1 hour) and are never written to disk.
- **Bring your own AI.** Any OpenAI-compatible endpoint: Groq, OpenAI, Gemini's OpenAI-compatible URL, and others.
- **Document insights.** Per-file page or sheet counts, word counts and estimated reading time.
- **Chat extras.** Suggested questions, copy any answer, save the conversation as text, clear the chat.
- Light and dark themes, a how-it-works guide, and a privacy notice on the page.
- Formats: PDF, DOCX, RTF, XLSX (up to 5 files, 10MB each). Export reports as PDF or TXT.

## How retrieval works

```mermaid
flowchart LR
  U[Upload files] --> P[Parse: page / sheet aware]
  P --> C[Chunk ~1000 chars + metadata]
  C --> I[(In-memory BM25 index<br/>per session)]
  U --> S[Map-reduce summary]
  Q[Question] --> I
  I -->|top 6 chunks| A[AI answers from excerpts only]
  A --> R[Answer + sources + quotes]
  I -->|no match| N[Not found in documents]
```

1. Each file is parsed into pages (PDF page number, Excel sheet, or the whole document for DOCX and RTF).
2. Pages are split into chunks that keep the filename and location.
3. A local BM25 keyword index is built per session. No embeddings and no extra API cost.
4. A question retrieves the top chunks. The AI sees only those, and must cite them by number. The backend maps the numbers back to file, location and quote.
5. If BM25 finds nothing, or the AI replies `NOT_FOUND`, the user gets a polite "not in your documents" answer.

## Setup

### Docker
```bash
cp backend/.env.example backend/.env   # then set AI_PROVIDER_KEY
docker compose up --build
```
Open http://localhost:8080.

### Local
Requirements: Python 3.12+, Node.js 20+.

```bash
# backend (http://localhost:8081)
cd backend
python -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env              # then set AI_PROVIDER_KEY
python main.py

# frontend (http://localhost:4200), in another terminal
cd frontend
npm ci
npm start                         # proxies /api to localhost:8081
```

### Configuration (`backend/.env`)
| Variable | Purpose | Default |
|---|---|---|
| `AI_PROVIDER_KEY` | API key | (required) |
| `AI_PROVIDER_URL` | OpenAI-compatible chat completions URL | Groq |
| `AI_PROVIDER_MODEL` | Model name | `llama-3.1-8b-instant` |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins | `http://localhost:4200` |
| `SESSION_TTL_SECONDS` | How long documents stay in memory | `3600` |

## API
| Method | Path | Description |
|---|---|---|
| `POST` | `/api/sessions` | Multipart: `files` (1-5) and `tone`. Returns `sessionId`, `summary`, `takeaways`. |
| `POST` | `/api/sessions/{id}/ask` | JSON `{question}`. Returns `{answer, sources: [{filename, location, quote}]}`. |
| `POST` | `/api/sessions/{id}/summarize` | JSON `{tone}`. Regenerates the summary. |
| `DELETE` | `/api/sessions/{id}` | Discards the session. |
| `GET` | `/api/health` | Health check. |

Tones: `executive`, `detailed`, `simplified`. AI failures return `502` (or `503` if no key is configured), never a fake summary.

## Tests
```bash
# backend: uses a fake AI, so it is free and needs no API key
cd backend
python -m pip install -r requirements-dev.txt
ruff check . && pytest

# frontend: headless Chrome
cd frontend
npm run test:ci
```
GitHub Actions runs backend lint and tests, the frontend build and tests, and Docker image builds on every push and pull request.

## Project layout
```
backend/   FastAPI app: parsing, chunking, BM25 search, sessions, AI client, tests
frontend/  Angular app
```
