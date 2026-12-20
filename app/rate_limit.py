from collections import defaultdict, deque
from time import time

from fastapi import HTTPException, Request, status

from app.config import settings

_hits: dict[str, deque[float]] = defaultdict(deque)


def client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def check_auth_rate(request: Request, bucket: str) -> None:
    key = f"{bucket}:{client_ip(request)}"
    now = time()
    window = settings.auth_rate_window_seconds
    hits = _hits[key]
    while hits and now - hits[0] > window:
        hits.popleft()
    if len(hits) >= settings.auth_rate_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Try again later.",
        )
    hits.append(now)
