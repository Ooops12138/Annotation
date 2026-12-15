"""SQLite authority, concurrent updates and recoverable run projections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
import json
import uuid

import pytest

from annotation.artifact_storage import find_run_directory
from annotation.persistence import PersistenceRepository
from annotation.run_state import project_run, publish_run_progress, update_run_progress


def new_id():
    return "run-state-" + uuid.uuid4().hex


def test_concurrent_progress_updates_keep_unrelated_metadata(tmp_path):
    database = tmp_path / "runs.sqlite3"
    run_id = new_id()
    with PersistenceRepository(database) as repo:
        repo.create_run(run_id=run_id, metadata={"prompt_profile": "mathematics"})
    ready = Barrier(2)

    def update(key):
        with PersistenceRepository(database) as repo:
            ready.wait(timeout=10)
            update_run_progress(repo, run_id, {key: True}, metadata={key: True})

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(update, ["first", "second"]))
    with PersistenceRepository(database) as repo:
        metadata = repo.get_run(run_id)["metadata"]
    assert metadata["prompt_profile"] == "mathematics"
    assert metadata["first"] and metadata["second"]
    assert metadata["progress"]["first"] and metadata["progress"]["second"]


def test_late_node_progress_cannot_overwrite_stop_or_terminal_status(tmp_path):
    run_id = new_id()
    with PersistenceRepository(tmp_path / "runs.sqlite3") as repo:
        repo.create_run(run_id=run_id, metadata={"prompt_profile": "mathematics"})
        publish_run_progress(repo, run_id, "ingest", {}, "completed")
        update_run_progress(repo, run_id, {"stop_requested": True}, status="stopping")
        publish_run_progress(repo, run_id, "review", {}, "completed")
        stopped = repo.get_run(run_id)
        assert stopped["status"] == stopped["metadata"]["progress"]["status"] == "stopping"
        assert stopped["metadata"]["progress"]["stage"] == "ingest"
        update_run_progress(repo, run_id, {"stop_reason": "user"}, status="cancelled")
        publish_run_progress(repo, run_id, "assemble", {}, "completed")
        assert repo.get_run(run_id)["status"] == "cancelled"
        resumed = update_run_progress(repo, run_id, {"phase": "resuming"}, status="running",
                                      clear_progress_keys=("stop_reason", "stop_requested"))
        assert resumed["metadata"]["prompt_profile"] == "mathematics"
        assert not {"stop_reason", "stop_requested"} & resumed["metadata"]["progress"].keys()
        assert resumed["error"] is resumed["finished_at"] is None


def test_identical_projection_does_not_rewrite_files(tmp_path):
    run_id = new_id()
    with PersistenceRepository(tmp_path / "runs.sqlite3") as repo:
        repo.create_run(run_id=run_id)
        directory = find_run_directory(run_id)
        paths = [directory / "run-info.json", directory / "README.md"]
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths]
        project_run(repo, run_id)
        assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths] == before


def test_projection_failure_keeps_commit_and_can_be_rebuilt(tmp_path, monkeypatch, caplog):
    import annotation.artifact_storage as storage
    run_id = new_id()
    with PersistenceRepository(tmp_path / "runs.sqlite3") as repo:
        repo.create_run(run_id=run_id)
        with monkeypatch.context() as patch:
            def fail(*args, **kwargs):
                raise OSError("projection storage unavailable")
            patch.setattr(storage, "write_run_projection", fail)
            update_run_progress(repo, run_id, status="failed", error="generation failed")
        assert repo.get_run(run_id)["status"] == "failed"
        assert "Cannot project committed run" in caplog.text
        path = find_run_directory(run_id) / "run-info.json"
        assert json.loads(path.read_text(encoding="utf-8"))["status"] == "running"
        project_run(repo, run_id)
        assert json.loads(path.read_text(encoding="utf-8"))["status"] == "failed"


def test_modified_projection_does_not_change_api_run_status(tmp_path):
    from annotation.api.persistence_service import load_run_payload
    run_id = new_id()
    with PersistenceRepository(tmp_path / "runs.sqlite3") as repo:
        repo.create_run(run_id=run_id, status="failed")
        path = find_run_directory(run_id) / "run-info.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["status"] = "succeeded"
        path.write_text(json.dumps(payload), encoding="utf-8")
        loaded = load_run_payload(repo, run_id)
        assert loaded["status"] == loaded["run"]["status"] == "failed"


@pytest.mark.parametrize("outcome, expected", [("complete", "succeeded"), ("blocked", "blocked"), ("stop", "cancelled"), ("error", "failed")])
def test_standalone_workflow_registers_sqlite_lifecycle(tmp_path, monkeypatch, outcome, expected):
    from annotation.workflow import runtime
    from annotation.workflow.control import RunStopped
    run_id = new_id()

    def invoke(*args, **kwargs):
        if outcome == "error":
            raise RuntimeError("generation failed")
        if outcome == "stop":
            return {"run_id": run_id, "__interrupt__": True}
        return {"run_id": run_id, "document": SimpleNamespace(status="accepted"),
                "review_report": SimpleNamespace(status="blocked" if outcome == "blocked" else "passed")}

    monkeypatch.setattr(runtime, "build_minimal_graph", lambda *args, **kwargs: SimpleNamespace(invoke=invoke))
    monkeypatch.setattr(runtime, "persist_workflow_snapshots", lambda state: state)
    if outcome in {"complete", "blocked"}:
        runtime.run_minimal_workflow(run_id=run_id, pdf_path=tmp_path / "book.pdf")
    else:
        with pytest.raises(RunStopped if outcome == "stop" else RuntimeError):
            runtime.run_minimal_workflow(run_id=run_id, pdf_path=tmp_path / "book.pdf")
    with PersistenceRepository() as repo:
        run = repo.get_run(run_id)
        assert run["status"] == run["metadata"]["progress"]["status"] == expected
    path = find_run_directory(run_id) / "run-info.json"
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == expected


@pytest.mark.parametrize("resume", [False, True])
def test_new_and_resume_workers_share_execution_and_cleanup(monkeypatch, resume):
    from annotation.api import routes
    from annotation.workflow.control import RunControl
    run_id = new_id()
    calls = []
    routes._run_controls[run_id] = RunControl(run_id)
    monkeypatch.setattr(routes, "_execute_run", lambda **kwargs: calls.append(kwargs))
    routes._background_run({"book_id": "book"}, run_id, run_id if resume else None)
    assert run_id not in routes._run_controls
    assert calls[0]["requested_run_id"] == run_id
    assert calls[0]["origin"] == ("resume" if resume else "workflow")
    assert calls[0]["resume_from_run_id"] == (run_id if resume else None)


def test_competing_standalone_run_cannot_change_active_run_state(tmp_path):
    from annotation.artifact_storage import execution_lock
    from annotation.workflow.runtime import run_minimal_workflow
    run_id = new_id()
    with PersistenceRepository() as repo:
        repo.create_run(run_id=run_id, metadata={"prompt_profile": "mathematics"})
        before = repo.get_run(run_id)
        with execution_lock(find_run_directory(run_id)):
            with pytest.raises(ValueError, match="active"):
                run_minimal_workflow(run_id=run_id, pdf_path=tmp_path / "book.pdf")
        assert repo.get_run(run_id) == before


@pytest.mark.parametrize("shared", [False, True])
def test_workflow_error_diagnostics_preserve_history_and_repository_ownership(tmp_path, monkeypatch, shared):
    from annotation.workflow import runtime
    run_id = new_id()

    def fail(*args, **kwargs):
        raise RuntimeError("private-generation-detail")

    monkeypatch.setattr(runtime, "build_minimal_graph", lambda *args, **kwargs: SimpleNamespace(invoke=fail))
    with PersistenceRepository() as repo:
        repo.create_run(run_id=run_id)
        for _ in range(2):
            with pytest.raises(RuntimeError, match="private-generation-detail"):
                runtime.run_minimal_workflow(run_id=run_id, pdf_path=tmp_path / "book.pdf",
                                             run_repository=repo if shared else None)
        assert repo.get_run(run_id)["status"] == ("running" if shared else "failed")
    text = (find_run_directory(run_id) / "execution" / "errors.log").read_text(encoding="utf-8")
    assert text.count("RuntimeError: private-generation-detail") == 2
    assert "Traceback" in text


def test_unwritable_diagnostics_preserve_original_api_failure(monkeypatch, tmp_path, caplog):
    from annotation import artifact_storage
    from annotation.api import routes
    from fastapi import HTTPException
    run_id = new_id()
    pdf = tmp_path / "failure.pdf"
    pdf.write_bytes(b"fixture")
    with PersistenceRepository() as repo:
        book = repo.register_book(pdf)

    def unavailable(*args, **kwargs):
        raise OSError("diagnostic filesystem unavailable")

    def fail():
        raise ValueError("original provider failure")

    monkeypatch.setattr(artifact_storage, "run_directory", unavailable)
    monkeypatch.setattr(routes, "create_provider_from_env", fail)
    with pytest.raises(HTTPException) as error:
        routes._execute_run(book=book, requested_run_id=run_id)
    assert isinstance(error.value.__cause__, ValueError)
    assert str(error.value.__cause__) == "original provider failure"
    with PersistenceRepository() as repo:
        assert repo.get_run(run_id)["status"] == "failed"
    assert "Cannot write private diagnostics" in caplog.text
