"""
Simple request limits (e.g. password reset, guest order tracking).

Counts hits per key in the cache for a fixed time window. Login lockouts are
handled separately by django-axes.
"""

from django.core.cache import cache


def is_rate_limited(key, limit, window_seconds):
    """Record one hit for `key`; return True if it is over `limit` in the window."""
    cache_key = f"ratelimit:{key}"
    if cache.add(cache_key, 1, window_seconds):
        return False
    try:
        count = cache.incr(cache_key)
    except ValueError:  # expired between add() and incr()
        cache.set(cache_key, 1, window_seconds)
        count = 1
    return count > limit


def client_ip(request):
    # Behind a proxy in production this must be revisited (Phase 10).
    return request.META.get("REMOTE_ADDR", "")
