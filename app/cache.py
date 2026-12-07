"""아주 단순한 in-memory TTL 캐시 (yfinance / KRX 호출 rate-limit 방지)."""
import functools
import threading
import time

from .config import CACHE_TTL_SEC

_store: dict = {}
_lock = threading.Lock()


def ttl_cache(ttl: int = CACHE_TTL_SEC):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            key = (fn.__module__, fn.__name__, args, tuple(sorted(kwargs.items())))
            now = time.time()
            with _lock:
                hit = _store.get(key)
                if hit and now - hit[0] < ttl:
                    return hit[1]
            val = fn(*args, **kwargs)
            with _lock:
                _store[key] = (now, val)
            return val

        wrapper.cache_clear = lambda: _store.clear()
        return wrapper

    return deco


def clear_all():
    with _lock:
        _store.clear()
