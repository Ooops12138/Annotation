from copy import deepcopy

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from annotation.domain import artifacts
from annotation.workflow.content_reflection import build_content_reflection_subgraph
from annotation.workflow.interactive_components import build_interactive_component_subgraph
from test_content_reflection_subgraph import (
    ScriptedContentProvider,
    _draft,
    _state as content_state,
)
from test_interactive_component_loop import (
    ScriptedComponentProvider,
    _interval_draft,
    _sandbox_ok,
    _state as component_state,
)


@pytest.mark.parametrize("retry", [False, True])
def test_content_reflection_does_not_mutate_input(retry):
    state = content_state()
    original = deepcopy(state)
    responses = ([_draft(refs=["unknown"])] if retry else []) + [
        _draft(refs=["src-1"]),
        {"issues": []},
    ]
    result = build_content_reflection_subgraph(
        ScriptedContentProvider(responses), max_attempts=3
    ).invoke(state)
    assert result["content_loop_trace"].final_status == "accepted"
    assert state == original
    if retry:
        assert result["content_loop_trace"].attempts[0].candidate_artifact.status != "accepted"


@pytest.mark.parametrize("not_needed", [False, True])
def test_component_reflection_does_not_mutate_input(not_needed):
    state = component_state()
    original = deepcopy(state)

    def unnecessary(request):
        return {
            "task_id": request.metadata["task_id"],
            "knowledge_unit_id": request.metadata["knowledge_unit_id"],
            "context_pack_id": request.metadata["context_pack_id"],
            "spec": None,
            "not_needed_reason": "No component required",
        }

    provider = ScriptedComponentProvider(
        [unnecessary] if not_needed else [_interval_draft, {"issues": []}]
    )
    result = build_interactive_component_subgraph(
        provider, max_attempts=3, sandbox_runner=_sandbox_ok
    ).invoke(state)
    assert result["interactive_component_loop_trace"].final_status == (
        "not_needed" if not_needed else "accepted"
    )
    assert state == original


def test_artifact_reexports_and_historical_checkpoint_names_roundtrip():
    from annotation.domain.artifacts.blueprint import KnowledgeUnit
    from annotation.domain.artifacts.quiz import QuizArtifact, QuizQuestion

    assert artifacts.KnowledgeUnit is KnowledgeUnit
    assert artifacts.QuizSetArtifact is QuizArtifact
    assert artifacts.QuizItem is QuizQuestion
    state = {"content": content_state(), "component": component_state()}
    serde = JsonPlusSerializer()
    encoded = serde.dumps_typed(state)
    assert b"annotation.domain.artifacts" in encoded[1]
    restored = serde.loads_typed(encoded)
    assert restored == state
    assert type(restored["content"]["unit"]) is artifacts.KnowledgeUnit
