"""Small state adapter shared by API and workers."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from typing import Any

try:
    import redis
except Exception:  # pragma: no cover
    redis = None


class TaskStore:
    def __init__(self) -> None:
        self._values: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        url = os.getenv("CELERY_RESULT_BACKEND", "")
        self._redis = None
        if redis and url.startswith("redis"):
            try:
                client = redis.Redis.from_url(url, decode_responses=True)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    def put(self, task_id: str, value: dict[str, Any]) -> None:
        value = {**value, "updated_at": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            self._values[task_id] = value
        if self._redis:
            self._redis.set(f"thermoitx:task:{task_id}", json.dumps(value), ex=86400)

    def update(self, task_id: str, **changes: Any) -> dict[str, Any]:
        current = self.get(task_id) or {"task_id": task_id}
        current.update(changes)
        self.put(task_id, current)
        return current

    def get(self, task_id: str) -> dict[str, Any] | None:
        # Redis is authoritative when configured because API and Celery worker
        # run in separate processes. The local cache is the fallback without Redis.
        if self._redis:
            try:
                raw = self._redis.get(f"thermoitx:task:{task_id}")
                if raw:
                    value = json.loads(raw)
                    with self._lock:
                        self._values[task_id] = value
                    return value
            except Exception:
                pass
        with self._lock:
            return self._values.get(task_id)


store = TaskStore()
