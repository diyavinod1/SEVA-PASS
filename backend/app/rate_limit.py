from datetime import datetime, timezone
from fastapi import HTTPException, Request, status
from app.database import get_db


def get_client_ip(request: Request) -> str:
    """Extract client IP safely, preferring X-Forwarded-For when behind a proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_ip = forwarded.split(",")[0].strip()
        if first_ip:
            return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _parse_utc(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def check_rate_limit(bucket_key: str, max_requests: int, window_seconds: int = 60) -> None:
    """
    Database-backed fixed-window rate limiter shared across workers.
    Raises HTTP 429 when max_requests is exceeded within window_seconds.
    """
    if max_requests <= 0:
        return

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT request_count, window_start FROM rate_limit_entries WHERE bucket_key = ?",
            (bucket_key,),
        )
        row = cursor.fetchone()

        if not row:
            try:
                cursor.execute(
                    "INSERT INTO rate_limit_entries (bucket_key, request_count, window_start) VALUES (?, ?, ?)",
                    (bucket_key, 1, now_iso),
                )
            except Exception:
                # Concurrent insert race: update existing entry instead
                cursor.execute(
                    "UPDATE rate_limit_entries SET request_count = request_count + 1 WHERE bucket_key = ?",
                    (bucket_key,),
                )
            return

        window_start = _parse_utc(row["window_start"])
        elapsed = (now - window_start).total_seconds()

        if elapsed >= window_seconds:
            cursor.execute(
                "UPDATE rate_limit_entries SET request_count = 1, window_start = ? WHERE bucket_key = ?",
                (now_iso, bucket_key),
            )
            return

        current_count = int(row["request_count"] or 0)
        if current_count >= max_requests:
            retry_after = max(1, int(window_seconds - elapsed))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many requests. Please try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )

        cursor.execute(
            "UPDATE rate_limit_entries SET request_count = request_count + 1 WHERE bucket_key = ?",
            (bucket_key,),
        )


def reset_rate_limit(bucket_key: str) -> None:
    """Remove a rate limit bucket (primarily for testing or admin reset)."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM rate_limit_entries WHERE bucket_key = ?", (bucket_key,))
