"""Fact Check artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .content import RetrievalCall
from .base import ReviewIssue


class FactCheckPolicy(BaseModel):
    """Bounded policy recorded with every post-generation fact-check run."""

    model_config = ConfigDict(extra="forbid")

    max_claims_per_unit: int = Field(default=20, ge=1, le=50)
    max_corrections_per_unit: int = Field(default=2, ge=0, le=2)
    textbook_result_limit: int = Field(default=5, ge=1, le=10)
    web_enabled: bool = False
    web_query_limit: int = Field(
        default=10,
        ge=0,
        le=20,
        description="Per-unit web search call budget across initial retrieval, follow-ups and correction rounds; failed calls count.",
    )


class FactCheckClaim(BaseModel):
    """One auditable assertion extracted from an accepted content artifact."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    artifact_id: str
    knowledge_unit_id: str
    target_id: str
    role: Literal["explanation", "quiz_question", "quiz_answer", "quiz_explanation"]
    kind: Literal["fact", "stance"]
    text: str = Field(min_length=1)
    query: str = Field(min_length=1)
    source_refs: list[str] = Field(default_factory=list)


class FactCheckEvidence(BaseModel):
    """A bounded textbook or external evidence excerpt retained in the trace."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    source_kind: Literal["textbook", "web"]
    provider: str
    locator: str
    text: str = Field(min_length=1)
    source_refs: list[str] = Field(default_factory=list)
    source_ref: str | None = None
    url: str | None = None
    rank: float | None = None


class FactCheckAssessment(BaseModel):
    """The policy decision for one claim, separate from learner-facing issues."""

    model_config = ConfigDict(extra="forbid")

    assessment_id: str
    claim_id: str
    verdict: Literal[
        "supported", "contradicted", "insufficient", "external_conflict", "stance", "error"
    ]
    judgement: str = Field(min_length=1)
    route: Literal["accept", "annotate", "revise_content", "regenerate_quiz", "exclude_quiz"]
    textbook_evidence: list[FactCheckEvidence] = Field(default_factory=list)
    external_evidence: list[FactCheckEvidence] = Field(default_factory=list)
    stop_reason: str | None = None


class FactCheckRoundTrace(BaseModel):
    """One check/correction pass for one knowledge unit."""

    model_config = ConfigDict(extra="forbid")

    round: int = Field(ge=0, le=2)
    content_artifact_id: str
    quiz_artifact_id: str | None = None
    claims: list[FactCheckClaim] = Field(default_factory=list)
    assessments: list[FactCheckAssessment] = Field(default_factory=list)
    route: Literal["accept", "annotate", "revise_content", "regenerate_quiz", "exclude_quiz"]
    correction_artifact_id: str | None = None
    stop_reason: str | None = None


class FactCheckUnitTrace(BaseModel):
    """Versioned A-003 trace for one knowledge unit after quiz generation."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    run_id: str
    task_id: str
    knowledge_unit_id: str
    max_corrections: int = Field(ge=0, le=2)
    retrieval_calls: list[RetrievalCall] = Field(default_factory=list)
    rounds: list[FactCheckRoundTrace] = Field(default_factory=list)
    final_status: Literal["accepted", "at_risk", "failed"]
    corrections_used: int = Field(ge=0, le=2)
    stop_reason: str
    final_content_artifact_id: str | None = None
    final_quiz_artifact_id: str | None = None


class FactCheckArtifact(BaseModel):
    """Run-level A-003 evidence artifact persisted independently of content."""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str
    run_id: str
    version: int = Field(ge=1)
    status: Literal["accepted", "at_risk", "failed"]
    created_by: str
    policy: FactCheckPolicy
    unit_traces: list[FactCheckUnitTrace] = Field(default_factory=list)
    issues: list[ReviewIssue] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)
    artifact_path: str | None = None


# Resolve local forward references after all contracts are defined.
FactCheckPolicy.model_rebuild()
FactCheckClaim.model_rebuild()
FactCheckEvidence.model_rebuild()
FactCheckAssessment.model_rebuild()
FactCheckRoundTrace.model_rebuild()
FactCheckUnitTrace.model_rebuild()
FactCheckArtifact.model_rebuild()
