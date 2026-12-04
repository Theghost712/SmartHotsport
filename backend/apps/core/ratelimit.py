"""Fixed-window counters in the shared cache (Redis in production).

Used for login lockout and one-time-code sending (SDD 10.6). Counters live only in
the cache: losing them during a Redis restart briefly relaxes a limit, which is
acceptable; it never blocks a legitimate user permanently.
"""

import hashlib

from django.core.cache import cache


def _key(scope: str, identity: str) -> str:
    digest = hashlib.sha256(identity.encode()).hexdigest()[:32]
    return f"rl:{scope}:{digest}"


def count(scope: str, identity: str) -> int:
    return int(cache.get(_key(scope, identity), 0))


def increment(scope: str, identity: str, window_seconds: int) -> int:
    key = _key(scope, identity)
    # add() only sets the key when absent, so the window starts at the first hit.
    if cache.add(key, 1, timeout=window_seconds):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        # Key expired between add() and incr(); start a new window.
        cache.set(key, 1, timeout=window_seconds)
        return 1


def is_limited(scope: str, identity: str, limit: int) -> bool:
    return count(scope, identity) >= limit


def reset(scope: str, identity: str) -> None:
    cache.delete(_key(scope, identity))
