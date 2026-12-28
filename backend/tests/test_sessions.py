from chunking import Page, chunk_pages
from sessions import SessionStore


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _chunks():
    return chunk_pages([Page("a.pdf", "p. 1", "hello world")])


def test_create_and_get():
    store = SessionStore()
    s = store.create(_chunks(), ["a.pdf"])
    assert store.get(s.id) is s
    assert store.get("missing") is None


def test_expires_after_ttl():
    clock = Clock()
    store = SessionStore(ttl_seconds=10, clock=clock)
    s = store.create(_chunks(), ["a.pdf"])
    clock.now = 11
    assert store.get(s.id) is None
    assert len(store) == 0


def test_access_extends_ttl():
    clock = Clock()
    store = SessionStore(ttl_seconds=10, clock=clock)
    s = store.create(_chunks(), ["a.pdf"])
    clock.now = 8
    assert store.get(s.id)
    clock.now = 15
    assert store.get(s.id)


def test_delete():
    store = SessionStore()
    s = store.create(_chunks(), ["a.pdf"])
    assert store.delete(s.id) is True
    assert store.delete(s.id) is False


def test_max_sessions_evicts_oldest():
    clock = Clock()
    store = SessionStore(max_sessions=2, clock=clock)
    first = store.create(_chunks(), ["a"])
    clock.now = 1
    store.create(_chunks(), ["b"])
    clock.now = 2
    store.create(_chunks(), ["c"])
    assert len(store) == 2
    assert store.get(first.id) is None
