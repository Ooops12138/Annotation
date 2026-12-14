"""Base artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation


class ArtifactBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: str
    run_id: str
    version: int = Field(ge=1)
    status: Literal[
        "draft", "checking", "accepted", "needs_revision", "blocked", "published", "fixture"
    ]
    source_refs: list[str] = Field(default_factory=list)
    created_by: str
    issues: list["ReviewIssue"] = Field(default_factory=list)


class ReviewIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    category: Literal[
        "fact",
        "logic",
        "formula",
        "coverage",
        "source",
        "transition",
        "conflict",
        "uncertainty",
        "stance",
    ]
    severity: Literal["info", "warning", "blocking"]
    message: str
    target_id: str | None = None
    # `layer` keeps the review meaning separate from the severity.  In the
    # first phase this lets the UI distinguish fact-risk annotations from
    # structural checks without pretending that an automated review has
    # reached a final verdict.
    layer: Literal["fact", "stance", "structure"] = "structure"
    source_refs: list[str] = Field(default_factory=list)
    suggested_action: str | None = None


# Resolve local forward references after all contracts are defined.
ArtifactBase.model_rebuild()
ReviewIssue.model_rebuild()
