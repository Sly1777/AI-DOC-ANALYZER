# SmartDoc AI

[![CI](https://github.com/Sly1777/AI-DOC-ANALYZER/actions/workflows/ci.yml/badge.svg)](https://github.com/Sly1777/AI-DOC-ANALYZER/actions/workflows/ci.yml)

Upload PDF, Word, Excel or RTF files, get a summary and key takeaways, then chat with your documents. Every answer comes with **real sources** (file, page or sheet, and the quoted passage).

## Features
- **Whole-document summaries.** Long documents are summarized in parts and combined, so nothing past the first few pages is ignored.
- **Retrieval-based Q&A.** Documents are split into chunks and ranked with BM25. Only the best passages go to the AI, plus a spread of others so broad questions work too.
- **Citations.** Answers link to `report.pdf, p. 4` or `budget.xlsx, sheet Q3` with the quoted passage.
- **Honest "not found".** If the answer is not in your documents, the app says so instead of guessing.
- **Private by design.** The server keeps nothing: the extracted text stays in the visitor's browser tab. Their text is sent to the AI provider you configure. No cookies or trackers.
- **Bring your own AI.** Any OpenAI-compatible endpoint: Groq, OpenAI, Gemini's OpenAI-compatible URL, and others.
- **Document insights.** Per-file page or sheet counts, word counts and estimated reading time.
- **Chat extras.** Suggested questions, copy any answer, save the conversation as text, clear the chat.
- Light and dark themes, a how-it-works guide, and a privacy notice on the page.
- Formats: PDF, DOCX, RTF, XLSX (up to 5 files, 4 MB each, about 100,000 words in total). Export reports as PDF or TXT.

## How retrieval works

```mermaid
flowchart LR
  U[Upload files] --> P[Parse: page / sheet aware]
  P --> C[Chunk ~1000 chars + metadata]
  C --> B[(Passages kept in<br/>the browser tab)]
  B --> I[BM25 search]
  U --> S[Map-reduce summary]
  Q[Question] --> I
  I -->|6 passages + summary| A[AI answers from excerpts only]
  A --> R[Answer + sources + quotes]
  A -->|NOT_FOUND| N[Not found in documents]
```

1. Each file is parsed into pages (PDF page number, Excel sheet, or the whole document for DOCX and RTF).
2. Pages are split into chunks that keep the filename and location.
3. The passages go back to the browser, which sends them along with each question. The server ranks them with a local BM25 keyword index and keeps nothing. No embeddings and no extra API cost.
4. A question retrieves up to 6 matching chunks, topped up with chunks spread evenly over the documents. The AI sees only those and the summary, and must cite chunks by number. The backend maps the numbers back to file, location and quote.
5. If the AI replies `NOT_FOUND`, the user gets a polite "not in your documents" answer.

## Setup

### Local development
Requirements: Python 3.12+, Node.js 20+.

```bash
# settings: one .env file in the project root
cp .env.example .env              # then set AI_PROVIDER_KEY

# backend (http://localhost:8081)
cd backend
python -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py

# frontend (http://localhost:4200), in another terminal
cd frontend
npm ci
npm start                         # proxies /api to localhost:8081
```

### Configuration (`.env` in the project root)
Variables set in the real environment take priority over the file. Never commit `.env`; git ignores it.

| Variable | Purpose | Default |
|---|---|---|
| `AI_PROVIDER_KEY` | API key | (required) |
| `AI_PROVIDER_URL` | OpenAI-compatible chat completions URL | Groq |
| `AI_PROVIDER_MODEL` | Model name | `openai/gpt-oss-20b` |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins | `http://localhost:4200` |
| `RATE_LIMIT_PER_MINUTE` | AI requests per visitor per minute | `20` |
| `RATE_LIMIT_TOTAL_PER_MINUTE` | AI requests per minute for all visitors | `120` |
| `RATE_LIMIT_PER_DAY` | AI requests per visitor in 24 hours | `100` |
| `RATE_LIMIT_TOTAL_PER_DAY` | AI requests in 24 hours for all visitors | `1000` |
| `HOST` | Address to listen on. Use `0.0.0.0` on a server | `127.0.0.1` |
| `PORT` | Port to listen on | `8081` |
| `FORWARDED_ALLOW_IPS` | Proxies trusted to report the visitor's address (not used on Vercel) | private networks |
| `SITE_URL` | Full site address for link previews, read by the frontend build. Vercel sets it by itself | |

## Deploying
Deploy the `main` branch.

### Vercel
`vercel.json` sets up the frontend and the backend as two services in one project. Set `AI_PROVIDER_KEY` in the project settings.

Rate limits are counted in memory, and Vercel can run several copies of the backend, so also add a rate limit rule for `/api/` under Firewall.

### Any other host
The backend serves the built website, so there is one process to run. The host needs Python 3.12+ and Node.js 20+.

```bash
# build
npm --prefix frontend ci && npm --prefix frontend run build
pip install -r backend/requirements.txt

# start, with AI_PROVIDER_KEY and HOST=0.0.0.0 set in .env or in the host's settings
python backend/main.py
```
- **HTTPS:** most hosting platforms provide it. On your own server, put a reverse proxy such as Caddy in front.
- **One backend only:** rate limits are counted in memory, so several copies would each allow the full amount.
- **AI costs:** anyone who can open the site can use your AI key. Set a spending limit with your provider.

## Security
- Rate limits per visitor and overall, by the minute and by the day, checked before an upload is read.
- Limits on file size, unpacked size, PDF pages, reading time and total text, against malicious files.
- Security headers on every response, including a strict Content-Security-Policy.
- Document text is treated as untrusted, and AI provider errors are logged on the server, not shown to visitors.
- There are no user accounts. Anyone who can open the site can use it.

## API
| Method | Path | Description |
|---|---|---|
| `POST` | `/api/documents` | Multipart: one `file`. Returns `{document, chunks}`. Nothing is stored. |
| `POST` | `/api/summarize` | JSON `{chunks, tone}`. Returns `{summary, takeaways}`. |
| `POST` | `/api/ask` | JSON `{chunks, summary, question}`. Returns `{answer, sources: [{filename, location, quote}]}`. |
| `GET` | `/api/health` | Health check. |

Tones: `executive`, `detailed`, `simplified`. AI failures return `502` (or `503` if the AI is busy or no key is configured), never a fake summary. Too many requests return `429`.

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
GitHub Actions runs backend lint and tests, and the frontend build and tests, on every push and pull request.

## Project layout
```
.env.example   Settings template, copy to .env
backend/       FastAPI app: parsing, chunking, BM25 search, rate limits, AI client, tests
frontend/      Angular app, served by the backend once built
```
