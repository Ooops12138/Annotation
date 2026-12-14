"""Document artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .base import ArtifactBase, ReviewIssue
from .component import InteractiveComponentSpec


class ReviewReport(BaseModel):
    """Versioned, auditable result of the basic document review stage."""

    model_config = ConfigDict(extra="forbid")
    artifact_id: str
    report_id: str
    run_id: str
    version: int = Field(ge=1)
    status: Literal["passed", "at_risk", "blocked", "needs_revision"]
    created_by: str
    document_id: str
    reviewed_artifact_id: str
    source_refs: list[str] = Field(default_factory=list)
    issues: list[ReviewIssue] = Field(default_factory=list)
    issue_counts: dict[str, int] = Field(default_factory=dict)
    checks: dict[str, str] = Field(default_factory=dict)
    human_review_required: bool = False
    revision_of: str | None = None
    recommendations: list[str] = Field(default_factory=list)
    artifact_path: str | None = None


class MarkdownNode(BaseModel):
    type: Literal["markdown"] = "markdown"
    id: str
    content: str
    source_refs: list[str] = Field(default_factory=list)


class CalloutNode(BaseModel):
    type: Literal["callout"] = "callout"
    id: str
    tone: Literal["info", "warning", "success"] = "info"
    title: str
    content: str
    source_refs: list[str] = Field(default_factory=list)


class QuizNode(BaseModel):
    type: Literal["quiz"] = "quiz"
    id: str
    question: str
    options: list[str]
    answer: str
    explanation: str
    source_refs: list[str] = Field(default_factory=list)


class InteractiveComponentNode(BaseModel):
    type: Literal["interactive_component"] = "interactive_component"
    id: str
    artifact_id: str
    spec: InteractiveComponentSpec
    source_refs: list[str] = Field(default_factory=list)


DocumentNode = Annotated[
    Union[MarkdownNode, CalloutNode, QuizNode, InteractiveComponentNode],
    Field(discriminator="type"),
]


class DocumentSection(BaseModel):
    type: Literal["section"] = "section"
    id: str
    title: str
    children: list[DocumentNode] = Field(default_factory=list)


class LearningDocument(ArtifactBase):
    document_id: str
    blueprint_version: str
    title: str
    sections: list[DocumentSection] = Field(default_factory=list)
    review_report_id: str | None = None


class RunMetadata(BaseModel):
    run_id: str
    status: str
    provider: str
    model: str
    config_version: str


# Resolve local forward references after all contracts are defined.
ReviewReport.model_rebuild()
MarkdownNode.model_rebuild()
CalloutNode.model_rebuild()
QuizNode.model_rebuild()
InteractiveComponentNode.model_rebuild()
DocumentSection.model_rebuild()
LearningDocument.model_rebuild()
RunMetadata.model_rebuild()
