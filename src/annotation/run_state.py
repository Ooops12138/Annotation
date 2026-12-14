"""SQLite run state, progress updates, and rebuildable filesystem projections."""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from annotation.persistence import PersistenceRepository

logger = logging.getLogger(__name__)
_projection_lock = threading.RLock()
RUN_STAGES = {
    "ingest": "读取教材", "prepare_blueprint": "理解教材结构", "hierarchical_blueprint": "整理学习蓝图",
    "plan_content_tasks": "规划知识单元", "prepare_content_tools": "准备教材检索工具",
    "content_reflection_loops": "生成并检查讲解", "generate_quiz_artifacts": "生成练习",
    "fact_check_artifacts": "核对关键事实", "interactive_component_loop": "准备互动内容",
    "assemble_document_ir": "装配学习文档", "validate_document_ir": "检查文档结构",
    "review": "完成质量检查", "assemble": "发布学习文档",
}


def update_run_progress(repo: PersistenceRepository, run_id: str,
                        progress: Mapping[str, Any] | None = None, **updates: Any) -> dict[str, Any]:
    """Merge run metadata and progress within the repository transaction."""
    return repo.update_run(run_id, progress=progress, merge_metadata=True, **updates)


def publish_run_progress(repo: PersistenceRepository, run_id: str, stage: str,
                         state: Mapping[str, Any], phase: str) -> None:
    if stage not in RUN_STAGES:
        return
    update_run_progress(repo, run_id, {
        "stage": stage, "label": RUN_STAGES[stage],
        "completed": list(RUN_STAGES).index(stage) + int(phase == "completed"),
        "total": len(RUN_STAGES), "status": "running", "phase": phase,
    }, expected_statuses={"running"},
        metadata={"prompt_profile": state["prompt_profile"]} if "prompt_profile" in state else None)


def project_run(repo: PersistenceRepository, run_id: str) -> None:
    """Rebuild a projection from committed state; filesystem failures cannot undo it."""
    from annotation.artifact_storage import write_run_projection
    try:
        with _projection_lock:
            run = repo.get_run(run_id)
            if run is not None:
                book = repo.get_book(run["book_id"]) if run.get("book_id") else None
                write_run_projection(run, book=book)
    except Exception:
        logger.exception("Cannot project committed run %s; rebuild with project_run", run_id)


def workflow_run_status(state: Mapping[str, Any], *, required_statuses: Iterable[str] = ()) -> str:
    """Classify final output once, before committing a run's terminal status."""
    statuses = set(required_statuses)
    for key in ("workflow_status", "content_loop_status", "fact_check_status"):
        statuses.add(str(state.get(key) or ""))
    for key in ("blueprint_loop_summary", "content_loop_summary", "fact_check_summary"):
        summary = state.get(key)
        if hasattr(summary, "model_dump"):
            summary = summary.model_dump()
        if isinstance(summary, Mapping):
            statuses.add(str(summary.get("final_status") or ""))
    if "failed" in statuses:
        return "failed"
    report = state.get("review_report")
    report_status = report.get("status") if isinstance(report, Mapping) else getattr(report, "status", None)
    if "blocked" in statuses:
        return "blocked"
    if state.get("errors"):
        return "failed"
    if report_status == "blocked":
        return "blocked"
    if state.get("document") is None or report is None:
        return "failed"
    return "succeeded"


def workflow_run_metadata(state: Mapping[str, Any]) -> dict[str, Any]:
    source = state.get("source_document")
    source_metadata = getattr(source, "run_metadata", {})
    return {
        "prompt_profile": state.get("prompt_profile"),
        "paths": {
            "source_json": source_metadata.get("json_path"),
            "source_markdown": source_metadata.get("markdown_path"),
            **{kind: state.get(key) for kind, key in (
                ("blueprint", "blueprint_artifact_path"), ("content", "content_artifact_path"),
                ("quiz", "quiz_artifact_path"), ("fact_check", "fact_check_artifact_path"),
                ("interactive_components", "interactive_component_artifact_path"),
                ("document", "document_artifact_path"), ("review", "review_report_path"),
                ("manifest", "run_manifest_path"),
            )},
        },
        "warnings": list(state.get("warnings", [])),
    }
