"""Limits on copilot questions, so one caller cannot use up the shared model quota."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Iterator

from fastapi import HTTPException, Request

QUESTIONS_PER_MINUTE = 10
MAX_AT_ONCE = 4  # each question holds a worker thread while the model answers

_lock = threading.Lock()
_recent: dict[str, deque[float]] = defaultdict(deque)
_running = 0


def limit_questions(request: Request) -> Iterator[None]:
    """Dependency: 429 when a caller asks too fast or too many are being answered."""
    global _running
    caller = request.client.host if request.client else ""
    now = time.monotonic()
    with _lock:
        for key in [k for k, times in _recent.items() if now - times[-1] > 60]:
            del _recent[key]
        times = _recent[caller]
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= QUESTIONS_PER_MINUTE or _running >= MAX_AT_ONCE:
            if not times:
                del _recent[caller]
            raise HTTPException(
                429, "Too many questions at once. Please wait a minute and try again."
            )
        times.append(now)
        _running += 1
    try:
        yield
    finally:
        with _lock:
            _running -= 1
