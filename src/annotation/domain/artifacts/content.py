"""Content artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .base import ArtifactBase, ReviewIssue


class ContentArtifact(ArtifactBase):
    """One readable Markdown artifact for a knowledge unit."""

    content_type: Literal["explanation"] = "explanation"
    knowledge_unit_ids: list[str] = Field(default_factory=list)
    title: str | None = None
    task_id: str | None = None
    context_pack_id: str | None = None
    prompt_version: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    content: str


class ContentTask(BaseModel):
    """Explicit unit of work for T-006 content generation.

    A task is deliberately smaller than a chapter.  It identifies the one
    knowledge unit being generated and the evidence/acceptance conditions that
    the orchestrator must provide to a content agent.
    """

    model_config = ConfigDict(extra="forbid")
    task_id: str
    run_id: str
    blueprint_version: str
    knowledge_unit_id: str
    title: str = ""
    covered_objectives: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Original knowledge_unit_id to assigned objective_id references.",
    )
    content_types: list[Literal["explanation", "quiz"]] = Field(
        default_factory=lambda: ["explanation", "quiz"]
    )
    # A quiz task is one structured call per unit.  ``None`` means the quiz
    # agent chooses the number of questions, including zero.  A supplied value
    # is an explicit count chosen by the course architect.
    quiz_count: int | None = Field(default=None, ge=0)
    depth_guidance: Literal["concise", "standard", "detailed"]
    source_refs: list[str] = Field(default_factory=list)
    interactive_component_policy: Literal["required", "skip"] = "skip"
    acceptance_criteria: list[str] = Field(default_factory=list)
    status: Literal["planned", "generating", "accepted", "needs_revision", "blocked"] = "planned"

    @model_validator(mode="after")
    def validate_content_types(self) -> "ContentTask":
        if self.content_types != ["explanation", "quiz"]:
            raise ValueError("content_types must be exactly ['explanation', 'quiz']")
        return self


class ContextExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_ref: str
    page_number: int = Field(ge=1)
    block_index: int = Field(ge=0)
    text: str
    source_refs: list[str] = Field(default_factory=list)
    chunk_ref: str | None = None


class RetrievalCall(BaseModel):
    """Immutable audit record for one textbook retrieval tool invocation."""

    model_config = ConfigDict(extra="forbid")
    call_id: str
    tool_name: str
    tool_version: str
    query: str
    limit: int = Field(ge=1)
    status: str
    metadata: dict[str, str | int | float | bool] = Field(default_factory=dict)
    error_code: str | None = None
    returned_excerpts: list[ContextExcerpt] = Field(default_factory=list)
    selected_source_refs: list[str] = Field(default_factory=list)


class ContextPack(BaseModel):
    """The bounded, auditable input assembled for one model call."""

    model_config = ConfigDict(extra="forbid")
    context_pack_id: str
    run_id: str
    task_id: str
    knowledge_unit_id: str
    source_refs: list[str] = Field(default_factory=list)
    declared_source_refs: list[str] = Field(default_factory=list)
    retrieved_source_refs: list[str] = Field(default_factory=list)
    retrieval_reason: list[str] = Field(default_factory=list)
    selected_source_refs: list[str] = Field(default_factory=list)
    excerpts: list[ContextExcerpt] = Field(default_factory=list)
    prerequisite_titles: list[str] = Field(default_factory=list)
    estimated_input_tokens: int = Field(ge=0)
    input_budget_tokens: int = Field(ge=0)
    omitted_source_refs: list[str] = Field(default_factory=list)
    retrieval_strategy: list[str] = Field(default_factory=list)
    source_snapshot: str | None = None
    retrieval_calls: list[RetrievalCall] = Field(default_factory=list)
    audit_version: str = "retrieval-audit-v2"


class ContentHardCheckResult(BaseModel):
    """Deterministic source, binding, and formula checks for one candidate."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "needs_revision", "blocked"]
    issues: list[ReviewIssue] = Field(default_factory=list)
    # The artifact itself remains in the attempt trace.  Keeping the result as
    # an ID reference avoids silently duplicating a candidate in every check.
    checked_artifact_id: str | None = None


class ContentCriticIssueDraft(BaseModel):
    """One pedagogical finding emitted by the content-quality Critic.

    Severity and loop routing intentionally do not appear in this model: the
    orchestrator maps these bounded codes to its deterministic policy.
    """

    model_config = ConfigDict(extra="forbid")

    code: Literal["coverage", "clarity", "organization"]
    message: str = Field(min_length=1)
    suggested_action: str | None = None


class ContentCritiqueDraft(BaseModel):
    """Structured, teaching-only Critic output for one content candidate."""

    model_config = ConfigDict(extra="forbid")

    issues: list[ContentCriticIssueDraft] = Field(default_factory=list)


class ContentAttemptTrace(BaseModel):
    """Auditable record for one initial-generation or revision attempt."""

    model_config = ConfigDict(extra="forbid")

    # Attempt zero is reserved for preflight blocks such as a missing
    # ContextPack, where no model call is allowed.
    attempt: int = Field(ge=0)
    generation_stage: Literal["initial", "revision", "skipped"] = "initial"
    generation_prompt: str | PromptReference = ""
    revision_prompt: str | PromptReference | None = None
    generation_raw_output: str = ""
    generation_parsed_output: dict[str, Any] | None = None
    # Each attempt produces one readable Markdown candidate. The complete
    # generation response remains available above for audit and retry.
    candidate_artifact: ContentArtifact | dict[str, Any] | None = None
    generation_status: Literal["succeeded", "schema_error", "provider_error", "skipped"] = "skipped"
    generation_error: str | None = None
    generation_error_category: str | None = None
    generation_provider_metadata: dict[str, Any] = Field(default_factory=dict)
    hard_check: ContentHardCheckResult | None = None
    critic_prompt: str | PromptReference | None = None
    critic_raw_output: str = ""
    critic_parsed_output: dict[str, Any] | None = None
    critic_status: Literal["succeeded", "schema_error", "provider_error", "skipped"] = "skipped"
    critic_error: str | None = None
    critic_error_category: str | None = None
    critic_provider_metadata: dict[str, Any] = Field(default_factory=dict)
    retrieval_decision: dict[str, Any] | None = None
    retrieval_calls: list[RetrievalCall] = Field(default_factory=list)
    feedback: list[ReviewIssue] = Field(default_factory=list)
    route: Literal["accept", "revise", "block", "fail"]
    stop_reason: (
        Literal[
            "accepted",
            "max_attempts",
            "attempts_exhausted",
            "non_retryable_provider_error",
            "context_pack_missing",
            "context_pack_empty",
            "retrieval_budget",
            "context_pack_source_over_budget",
            "upstream_failure",
        ]
        | None
    ) = None


class ContentUnitLoopTrace(BaseModel):
    """Versioned trace for one knowledge unit's content reflection loop."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    run_id: str
    task_id: str
    knowledge_unit_id: str
    # ``None`` records an explicit preflight failure before a ContextPack was
    # available; completed attempts must point at the pack used by the call.
    context_pack_id: str | None = None
    max_attempts: int = Field(ge=1, le=3)
    attempts: list[ContentAttemptTrace] = Field(default_factory=list)
    final_status: Literal["accepted", "blocked", "failed", "skipped"]
    final_attempt: int = Field(ge=0)
    stop_reason: Literal[
        "accepted",
        "max_attempts",
        "attempts_exhausted",
        "non_retryable_provider_error",
        "context_pack_missing",
        "context_pack_empty",
        "retrieval_budget",
        "context_pack_source_over_budget",
        "upstream_failure",
    ]
    final_content_artifact_id: str | None = None
    artifact_path: str | None = None


# Resolve local forward references after all contracts are defined.
ContentArtifact.model_rebuild()
ContentTask.model_rebuild()
ContextExcerpt.model_rebuild()
RetrievalCall.model_rebuild()
ContextPack.model_rebuild()
ContentHardCheckResult.model_rebuild()
ContentCriticIssueDraft.model_rebuild()
ContentCritiqueDraft.model_rebuild()
ContentAttemptTrace.model_rebuild()
ContentUnitLoopTrace.model_rebuild()
