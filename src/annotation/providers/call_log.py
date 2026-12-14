"""Local JSONL logging for model requests and responses."""

from __future__ import annotations

from dataclasses import dataclass

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from annotation.config import STORAGE_DIR


_LOCK = threading.Lock()


@dataclass(frozen=True)
class ModelCallRequest:
    provider: str
    model: str
    base_url: str | None
    request_type: str
    metadata: Mapping[str, Any]
    prompt: str
    system_prompt: str | None
    max_output_tokens: int | None
    temperature: float | None
    thinking: str | None = None


@dataclass(frozen=True)
class ModelCallResult:
    output: str = ""
    parsed_output: Any | None = None
    reasoning_output: str | None = None
    usage: Mapping[str, int] | None = None
    duration_ms: int | None = None
    finish_reason: str | None = None
    status: str = "success"
    error: str | None = None


def log_model_call(
    *,
    provider: str,
    model: str,
    base_url: str | None,
    request_type: str,
    metadata: Mapping[str, Any],
    prompt: str,
    system_prompt: str | None,
    max_output_tokens: int | None,
    temperature: float | None,
    output: str = "",
    parsed_output: Any | None = None,
    reasoning_output: str | None = None,
    usage: Mapping[str, int] | None = None,
    duration_ms: int | None = None,
    finish_reason: str | None = None,
    thinking: str | None = None,
    status: str = "success",
    error: str | None = None,
) -> None:
    """Compatibility entrypoint for existing callers."""
    return write_model_call(
        request=ModelCallRequest(
            provider=provider,
            model=model,
            base_url=base_url,
            request_type=request_type,
            metadata=metadata,
            prompt=prompt,
            system_prompt=system_prompt,
            max_output_tokens=max_output_tokens,
            temperature=temperature,
            thinking=thinking,
        ),
        result=ModelCallResult(
            output=output,
            parsed_output=parsed_output,
            reasoning_output=reasoning_output,
            usage=usage,
            duration_ms=duration_ms,
            finish_reason=finish_reason,
            status=status,
            error=error,
        ),
    )


def write_model_call(request: ModelCallRequest, result: ModelCallResult) -> None:
    provider = request.provider
    model = request.model
    base_url = request.base_url
    request_type = request.request_type
    metadata = request.metadata
    prompt = request.prompt
    system_prompt = request.system_prompt
    max_output_tokens = request.max_output_tokens
    temperature = request.temperature
    thinking = request.thinking
    output = result.output
    parsed_output = result.parsed_output
    reasoning_output = result.reasoning_output
    usage = result.usage
    duration_ms = result.duration_ms
    finish_reason = result.finish_reason
    status = result.status
    error = result.error
    try:
        configured_path = os.getenv("MODEL_CALL_LOG_PATH")
        path = Path(configured_path) if configured_path else STORAGE_DIR / "model-calls.jsonl"
        record = {
            "call_id": f"call-{uuid.uuid4().hex[:12]}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "provider": provider,
            "model": model,
            "base_url": base_url,
            "request_type": request_type,
            "metadata": dict(metadata),
            "input": {
                "system_prompt": system_prompt,
                "prompt": prompt,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
                "thinking": thinking,
            },
            "output": output,
            "reasoning_output": reasoning_output,
            "parsed_output": parsed_output,
            "usage": dict(usage or {}),
            "duration_ms": duration_ms,
            "finish_reason": finish_reason,
            "status": status,
            "error": error,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        with _LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
    except Exception:
        logging.getLogger(__name__).warning("Failed to write model call log", exc_info=True)
