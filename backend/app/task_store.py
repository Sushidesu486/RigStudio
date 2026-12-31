"""Small state adapter shared by API and workers."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import redis
except Exception:  # pragma: no cover
    redis = None


class TaskStore:
    def __init__(self, task_dir: str | Path | None = None) -> None:
        self._values: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        data_dir = Path(os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
        self._task_dir = Path(task_dir or os.getenv("THERMOITX_TASK_DIR", str(data_dir / "tasks")))
        self._task_dir.mkdir(parents=True, exist_ok=True)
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
            self._write_file(task_id, value)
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
            value = self._values.get(task_id)
            if value is not None:
                return value
            path = self._task_dir / f"{task_id}.json"
            try:
                if path.exists():
                    value = json.loads(path.read_text(encoding="utf-8"))
                    self._values[task_id] = value
                    return value
            except (OSError, json.JSONDecodeError):
                return None
            return None

    def recoverable(self) -> list[dict[str, Any]]:
        """Return tasks that need to be requeued after a process restart."""
        recovered: list[dict[str, Any]] = []
        for path in self._task_dir.glob("*.json"):
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if value.get("status") in {"queued", "running"} and value.get("request"):
                recovered.append(value)
        return recovered

    def _write_file(self, task_id: str, value: dict[str, Any]) -> None:
        path = self._task_dir / f"{task_id}.json"
        temporary = path.with_suffix(".json.tmp")
        try:
            temporary.write_text(json.dumps(value), encoding="utf-8")
            temporary.replace(path)
        finally:
            if temporary.exists():
                temporary.unlink()


store = TaskStore()
