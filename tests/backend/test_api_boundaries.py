import asyncio
import io
import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from annotation.api import routes
from annotation.main import app
from annotation.persistence import PersistenceRepository
from annotation.providers.models import ProviderCapabilities


@pytest.fixture
def book_database(monkeypatch, tmp_path):
    database = tmp_path / "library.sqlite3"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"fixture")
    repo = PersistenceRepository(database)
    book = repo.register_book(pdf)
    repo.close()
    monkeypatch.setattr(routes, "repository", lambda: PersistenceRepository(database))
    return book, database


def test_upload_limit_and_worker_thread(monkeypatch):
    monkeypatch.setattr(routes, "MAX_UPLOAD_BYTES", 4)
    main_thread = threading.get_ident()
    called = []

    def register(data, filename):
        called.append((threading.get_ident(), data, filename))
        return {"status": "ok"}

    monkeypatch.setattr(routes, "_register_uploaded_book", register)
    with pytest.raises(HTTPException) as error:
        asyncio.run(routes.upload_book(UploadFile(io.BytesIO(b"12345"), filename="book.pdf")))
    assert error.value.status_code == 413
    assert not called
    assert asyncio.run(routes.upload_book(UploadFile(io.BytesIO(b"1234"), filename="book.pdf"))) == {"status": "ok"}
    assert called[0][0] != main_thread
    assert called[0][1:] == (b"1234", "book.pdf")


def test_pdf_error_details_are_logged_only(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(routes, "STORAGE_DIR", tmp_path)

    def fail(*args):
        raise ValueError("private filesystem or parser detail")

    monkeypatch.setattr(routes.fitz, "open", fail)
    response = TestClient(app).post("/api/books", files={"file": ("book.pdf", b"broken", "application/pdf")})
    assert response.status_code == 400
    assert "private" not in response.text
    assert "private filesystem or parser detail" in caplog.text
    assert not list((tmp_path / "uploads").iterdir())


def test_provider_failure_does_not_leak_into_run_or_response(monkeypatch, book_database, caplog):
    book, database = book_database

    def fail():
        raise ValueError("private-api-key-and-config")

    monkeypatch.setattr(routes, "create_provider_from_env", fail)
    response = TestClient(app).post("/api/runs", json={"book_id": book["book_id"], "run_id": "redacted"})
    assert response.status_code == 500
    assert "private" not in response.text
    repo = PersistenceRepository(database)
    try:
        run = repo.get_run("redacted")
        assert run["status"] == "failed"
        assert "private" not in str(run)
    finally:
        repo.close()
    assert "private-api-key-and-config" in caplog.text
    from annotation.artifact_storage import find_run_directory
    diagnostic = find_run_directory("redacted") / "execution" / "errors.log"
    assert "ValueError: private-api-key-and-config" in diagnostic.read_text(encoding="utf-8")
    assert "private" not in TestClient(app).get("/api/runs/redacted").text


@pytest.mark.parametrize("background", [False, True])
def test_workflow_failure_is_private_but_persisted(monkeypatch, book_database, background):
    from annotation.artifact_storage import find_run_directory
    book, database = book_database
    run_id = "diagnostic-workflow-" + str(background)
    provider = SimpleNamespace(provider="test", model="test", config_version="v1")
    monkeypatch.setattr(routes, "create_provider_from_env", lambda: provider)

    def fail(**kwargs):
        try:
            raise ValueError("private-root-cause")
        except ValueError as exc:
            raise RuntimeError("private-workflow-detail") from exc

    monkeypatch.setattr(routes, "run_minimal_workflow", fail)
    client = TestClient(app)
    if background:
        routes._background_run(book, run_id)
    else:
        response = client.post("/api/runs", json={"book_id": book["book_id"], "run_id": run_id})
        assert response.status_code == 500
        assert "private" not in response.text
    diagnostic = (find_run_directory(run_id) / "execution" / "errors.log").read_text(encoding="utf-8")
    assert "Traceback" in diagnostic
    assert "ValueError: private-root-cause" in diagnostic
    assert "RuntimeError: private-workflow-detail" in diagnostic
    with PersistenceRepository(database) as repo:
        assert repo.get_run(run_id)["status"] == "failed"
        assert "private" not in str(repo.get_run(run_id))
    response = client.get(f"/api/runs/{run_id}")
    assert response.status_code == 200
    assert "private" not in response.text
    assert client.get(f"/api/runs/{run_id}/artifacts/errors.log").status_code == 404


def test_create_run_has_one_shape_for_new_saved_and_async(monkeypatch, book_database):
    book, _ = book_database
    run = {"run_id": "same-shape", "book_id": book["book_id"], "status": "succeeded"}
    loaded = {"run": run, "artifacts": [], "document_record": {}}
    monkeypatch.setattr(routes, "_execute_run", lambda **kwargs: {"stored": False, "state": {}, "result": {"run": run}})
    client = TestClient(app)
    fresh = client.post("/api/runs", json={"book_id": book["book_id"]}).json()
    monkeypatch.setattr(routes, "_execute_run", lambda **kwargs: {"stored": True, "payload": loaded})
    saved = client.post("/api/runs", json={"book_id": book["book_id"]}).json()
    monkeypatch.setattr(routes, "_run_executor", SimpleNamespace(submit=lambda *args: None))
    try:
        pending = client.post("/api/runs", json={"book_id": book["book_id"], "run_id": "pending-shape", "async_run": True}).json()
        assert fresh.keys() == saved.keys() == pending.keys()
        assert all(isinstance(item["artifacts"], dict) for item in (fresh, saved, pending))
        assert fresh["book_id"] == saved["book_id"] == pending["book_id"]
    finally:
        routes._run_controls.pop("pending-shape", None)


@pytest.mark.parametrize("profile,allowed", [("offline", True), ("live", False)])
def test_publication_uses_explicit_capability(monkeypatch, book_database, profile, allowed):
    book, _ = book_database
    provider = SimpleNamespace(profile=profile, provider="test", model="test", config_version="v1",
                               capabilities=ProviderCapabilities(allows_document_publication=allowed))
    monkeypatch.setattr(routes, "create_provider_from_env", lambda: provider)
    monkeypatch.setattr(routes, "run_minimal_workflow", lambda **kwargs: {})
    received = []

    def persist(repo, **kwargs):
        received.append(kwargs["publish_document"])
        return {"run": repo.get_run("capability-test")}

    monkeypatch.setattr(routes, "persist_workflow_result", persist)
    routes._execute_run(book=book, requested_run_id="capability-test")
    assert received == [allowed]
