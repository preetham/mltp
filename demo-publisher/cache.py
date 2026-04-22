import threading
import time
from dataclasses import dataclass

TTL = 300  # 5 minutes


@dataclass
class CacheEntry:
    payload_dict: dict
    html_bytes: int
    cached_at: float  # time.monotonic()


_store: dict[str, CacheEntry] = {}
_lock = threading.Lock()


def get(url: str) -> CacheEntry | None:
    with _lock:
        entry = _store.get(url)
    if entry is None:
        return None
    if time.monotonic() - entry.cached_at > TTL:
        with _lock:
            _store.pop(url, None)
        return None
    return entry


def set(url: str, payload_dict: dict, html_bytes: int) -> None:
    entry = CacheEntry(
        payload_dict=payload_dict,
        html_bytes=html_bytes,
        cached_at=time.monotonic(),
    )
    with _lock:
        _store[url] = entry


def size() -> int:
    with _lock:
        return len(_store)
