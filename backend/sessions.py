import threading
import time
import uuid
from dataclasses import dataclass

from chunking import Chunk
from search import BM25Index


@dataclass
class Session:
    id: str
    chunks: list[Chunk]
    index: BM25Index
    filenames: list[str]
    summary: str = ""
    expires_at: float = 0.0


class SessionStore:
    """In-memory sessions with a sliding TTL. Nothing is ever written to disk."""

    def __init__(self, ttl_seconds: int = 3600, max_sessions: int = 100, clock=time.monotonic):
        self.ttl = ttl_seconds
        self.max_sessions = max_sessions
        self._clock = clock
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _purge(self) -> None:
        now = self._clock()
        for sid in [s for s, v in self._sessions.items() if v.expires_at <= now]:
            del self._sessions[sid]

    def create(self, chunks: list[Chunk], filenames: list[str], summary: str = "") -> Session:
        index = BM25Index(chunks)  # slow for big documents, so built outside the lock
        with self._lock:
            self._purge()
            while len(self._sessions) >= self.max_sessions:
                oldest = min(self._sessions.values(), key=lambda s: s.expires_at)
                del self._sessions[oldest.id]
            session = Session(uuid.uuid4().hex, chunks, index, filenames, summary, self._clock() + self.ttl)
            self._sessions[session.id] = session
            return session

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            self._purge()
            session = self._sessions.get(session_id)
            if session:
                session.expires_at = self._clock() + self.ttl
            return session

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def __len__(self) -> int:
        with self._lock:
            self._purge()
            return len(self._sessions)
