import time


class AttemptLimiter:
    """In-memory sliding-window limiter for failed or sensitive attempts. Single process only.

    ``blocked`` and ``record`` are synchronous on purpose: callers check and record without an
    ``await`` in between, so concurrent requests cannot slip past the limit together.
    """

    def __init__(self, window_seconds: int = 900, max_keys: int = 10_000) -> None:
        self.window = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        hits = self._hits.get(key)
        if not hits:
            return []
        cutoff = time.monotonic() - self.window
        recent = [t for t in hits if t > cutoff]
        if recent:
            self._hits[key] = recent
        else:
            del self._hits[key]
        return recent

    def blocked(self, key: str, limit: int) -> bool:
        return len(self._recent(key)) >= limit

    def record(self, key: str) -> None:
        if key not in self._hits and len(self._hits) >= self.max_keys:
            self._evict()
        self._hits.setdefault(key, []).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)

    def _evict(self) -> None:
        """Bound memory: drop expired keys, then the oldest ones, so key spraying can't grow it."""
        for key in list(self._hits):
            self._recent(key)
        if len(self._hits) >= self.max_keys:
            for key in list(self._hits)[: max(1, self.max_keys // 10)]:  # oldest first
                del self._hits[key]
