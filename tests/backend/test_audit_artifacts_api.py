import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from annotation.api import routes
from annotation.domain.artifacts import SourceBlock
from annotation.main import app
from annotation.retrieval import index_source_blocks


@pytest.mark.parametrize("kind", ["fact_check", "interactive_component"])
def test_audit_artifact_uses_shared_contract(monkeypatch, tmp_path, kind):
    payload = {"unit_traces": [{"trace_id": "trace"}], "summary": {"unit_count": 1}}
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps({"fact_check": payload} if kind == "fact_check" else payload), encoding="utf-8")
    monkeypatch.setattr(routes, "repository", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(routes, "load_run_payload", lambda *args: {
        "artifacts": [{"kind": kind, "path": str(path)}], f"{kind}_summary": payload["summary"],
    })
    response = TestClient(app).get(f"/api/runs/run-1/artifacts/{kind}")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "run_id": "run-1", "kind": kind,
                               "summary": payload["summary"], "artifact": payload, "artifact_path": str(path)}


def test_source_search_reuses_persisted_index_without_parsing(monkeypatch, tmp_path):
    import annotation.ingestion.pdf_parser as parser
    def forbidden(*args, **kwargs):
        raise AssertionError("Search must not parse a textbook")
    monkeypatch.setattr(parser, "parse_pdf", forbidden)
    database = tmp_path / "source.sqlite3"
    index_source_blocks(str(database), [SourceBlock(
        artifact_id="block", run_id="run", version=1, status="accepted", created_by="test",
        source_ref="src-1", document_id="source", page_number=1, block_index=0,
        text="persistent searchable evidence", text_hash="hash", parser_version="test", bbox=(0, 0, 1, 1),
    )])
    monkeypatch.setattr(routes, "SOURCE_INDEX_PATH", database)
    client = TestClient(app)
    first = client.get("/api/source-search", params={"query": "evidence"})
    second = client.get("/api/source-search", params={"query": "evidence"})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["results"][0]["source_ref"] == "src-1"
