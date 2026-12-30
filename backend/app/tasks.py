"""Celery entry point plus a direct function for local development."""
from __future__ import annotations

import os
from typing import Any

from celery import Celery

from cfd_engine.runner import SimulationRunner
from cfd_engine.schemas import SimulationRequest

from .task_store import store

celery_app = Celery(
    "thermoitx",
    broker=os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0"),
    backend=os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1"),
)
celery_app.conf.update(task_track_started=True, task_serializer="json", result_serializer="json", accept_content=["json"])


def execute_simulation(task_id: str, request_data: dict[str, Any]) -> dict[str, Any]:
    request = SimulationRequest.model_validate(request_data)
    store.update(task_id, status="running", progress=1, message="Worker started", residuals=[])

    def progress(value: int, message: str, residual: Any) -> None:
        current = store.get(task_id) or {}
        residuals = current.get("residuals", [])
        if residual is not None:
            residuals = [*residuals, residual.model_dump()]
        store.update(task_id, status="running", progress=value, message=message, residuals=residuals)

    try:
        result = SimulationRunner().run(task_id, request, progress)
    except Exception as exc:
        store.update(task_id, status="failed", progress=100, message="Simulation failed", error=str(exc))
        raise
    payload = result.model_dump()
    store.update(task_id, status="succeeded", progress=100, message="Simulation complete", result=payload)
    return payload


@celery_app.task(bind=True, name="thermoitx.run_simulation")
def run_simulation(self, request_data: dict[str, Any]) -> dict[str, Any]:
    task_id = self.request.id
    return execute_simulation(task_id, request_data)
