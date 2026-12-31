from pathlib import Path

from backend.app.task_store import TaskStore


def test_task_store_persists_and_recovers(tmp_path: Path):
    task_id = "recoverable-task"
    store = TaskStore(tmp_path / "tasks")
    store.put(task_id, {"task_id": task_id, "status": "running", "request": {"max_steps": 20}})

    reloaded = TaskStore(store._task_dir)
    assert reloaded.get(task_id)["status"] == "running"
    assert reloaded.recoverable()[0]["task_id"] == task_id

    reloaded.update(task_id, status="succeeded", result={"ok": True})
    assert reloaded.recoverable() == []
