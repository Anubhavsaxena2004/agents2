import hashlib
import json
import logging
import os
import threading
import time
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


class DiscoveryCache:
    _memory: ClassVar[dict[str, tuple[float, str]]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, ttl_seconds: int | None = None):
        configured_ttl = int(os.getenv("DISCOVERY_CACHE_TTL_SECONDS", "1800"))
        self.ttl = ttl_seconds if ttl_seconds is not None else configured_ttl
        if self.ttl <= 0:
            raise ValueError("Discovery cache TTL must be greater than zero.")

    @staticmethod
    def make_key(
        source: str,
        query: str,
        location: str,
        remote_ok: bool = True,
    ) -> str:
        raw = (
            f"{source.lower()}|{query.strip().lower()}|"
            f"{location.strip().lower()}|remote={remote_ok}"
        )
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
        return f"careerpilot:discovery:{source}:{digest}"

    async def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._memory.get(key)
            if entry is None:
                return None
            expires_at, payload = entry
            if time.time() >= expires_at:
                self._memory.pop(key, None)
                return None

        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            logger.warning("Discarding invalid cached discovery payload for key %s.", key)
            with self._lock:
                self._memory.pop(key, None)
            return None

    async def set(self, key: str, value: Any) -> None:
        payload = json.dumps(value, default=str)
        with self._lock:
            self._memory[key] = (time.time() + self.ttl, payload)

    @classmethod
    def clear_memory(cls) -> None:
        with cls._lock:
            cls._memory.clear()
