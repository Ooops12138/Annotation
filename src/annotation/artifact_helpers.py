"""Shared artifact summaries and explicit run-identity formatting policies."""
from __future__ import annotations
import re
from pathlib import Path
from typing import Any, Mapping
from annotation.serialization import model_dump


def safe_run_id(value: str, *, preserve_unicode: bool = False) -> str:
    if preserve_unicode:
        return "".join(char if char.isalnum() or char in "-_." else "-" for char in value).strip(".-") or "run"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-") or "run"


def content_loop_summary(state: Mapping[str, Any], *, trace_path: Path | None = None) -> dict[str, Any] | None:
    summary = state.get("content_loop_summary")
    if summary is not None:
        payload = dict(model_dump(summary)) if isinstance(model_dump(summary), Mapping) else {}
    else:
        traces = [model_dump(value) for value in (state.get("content_loop_traces") or [])]
        if not traces:
            return None
        statuses = [str(item.get("final_status") or item.get("status") or "") for item in traces]
        payload = {
            "unit_count": len(traces),
            "accepted_count": sum(status == "accepted" for status in statuses),
            "blocked_count": sum(status == "blocked" for status in statuses),
            "failed_count": sum(status == "failed" for status in statuses),
            "attempt_count": sum(len(item.get("attempts") or []) for item in traces),
            "final_status": "failed" if "failed" in statuses else "blocked" if "blocked" in statuses else "accepted",
        }
    status = state.get("content_loop_status")
    if status and not payload.get("final_status"):
        payload["final_status"] = status
    path = state.get("content_loop_trace_path") or payload.get("trace_path") or (str(trace_path.resolve()) if trace_path else None)
    if path:
        payload["trace_path"] = path
    return payload


def fact_check_summary(state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the compact A-003 result without duplicating its full trace."""

    summary = state.get("fact_check_summary")
    artifact = state.get("fact_check_artifact")
    artifact_payload = model_dump(artifact) if artifact is not None else None
    if summary is None and isinstance(artifact_payload, Mapping):
        summary = artifact_payload.get("summary")
    payload = model_dump(summary) if summary is not None else None
    result = dict(payload) if isinstance(payload, Mapping) else {}
    status = state.get("fact_check_status")
    if not status and isinstance(artifact_payload, Mapping):
        status = artifact_payload.get("status")
    if status and not result.get("final_status"):
        result["final_status"] = status
    return result or None


def interactive_component_summary(state: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the compact A-004 result without duplicating its full trace."""

    summary = state.get("interactive_component_summary")
    trace = state.get("interactive_component_loop_trace")
    payload = model_dump(summary) if summary is not None else None
    result = dict(payload) if isinstance(payload, Mapping) else {}
    if not result and trace is not None:
        trace_payload = model_dump(trace)
        if isinstance(trace_payload, Mapping):
            result = {
                "component_count": len(state.get("interactive_component_artifacts", [])),
                "attempt_count": len(trace_payload.get("attempts") or []),
                "final_status": trace_payload.get("final_status"),
                "stop_reason": trace_payload.get("stop_reason"),
            }
    trace_payload = model_dump(trace) if trace is not None else None
    status = state.get("interactive_component_status") or (trace_payload.get("final_status") if isinstance(trace_payload, Mapping) else None)
    if status and not result.get("final_status"):
        result["final_status"] = status
    path = state.get("interactive_component_artifact_path") or result.get("trace_path")
    if path:
        result["trace_path"] = path
    return result or None



def blueprint_loop_summary(
    state: Mapping[str, Any],
    *,
    trace_path: Path | None = None,
) -> dict[str, Any] | None:
    hierarchy = state.get("blueprint_hierarchy_trace")
    if hierarchy is not None:
        trace = model_dump(hierarchy)
        calls = trace.get("calls", [])
        return {"mode": "hierarchical", "attempt_count": len(calls),
            "model_call_count": sum(c.get("model_called", False) for c in calls),
            "cache_hit_count": sum(c.get("cache_hit", False) for c in calls),
            "window_count": len(trace.get("windows", [])),
            "accepted_window_count": sum(w.get("status") in {"accepted", "skipped"} for w in trace.get("windows", [])),
            "final_status": trace.get("final_status"), "stop_reason": trace.get("stop_reason"),
            "trace_path": state.get("blueprint_trace_path") or (str(trace_path.resolve()) if trace_path else None)}
    return None
