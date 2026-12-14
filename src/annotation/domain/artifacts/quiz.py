"""Quiz artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .base import ArtifactBase


class QuizQuestion(BaseModel):
    """One learner-facing single-choice item inside a quiz artifact.

    The question keeps its own target and evidence references so a coverage
    report can audit an individual item without parsing generated prose.
    """

    model_config = ConfigDict(extra="forbid")
    question_id: str
    knowledge_unit_id: str
    target_objectives: list[str] = Field(
        default_factory=list, description="Assigned objective_id references, never objective text."
    )
    question: str
    options: list[str] = Field(default_factory=list)
    answer: str
    explanation: str
    source_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_choice_contract(self) -> "QuizQuestion":
        # Keep option identity exact: the renderer compares the selected value
        # and answer by string equality, so validation must not accept a
        # whitespace-normalized answer that is absent from the persisted list.
        options = list(self.options)
        if len(options) < 2:
            raise ValueError("quiz question requires at least two options")
        if any(not option.strip() for option in options):
            raise ValueError("quiz options must not be empty")
        if len(set(options)) != len(options):
            raise ValueError("quiz options must be unique")
        if self.answer not in options:
            raise ValueError("quiz answer must be one of the options")
        if options.count(self.answer) != 1:
            raise ValueError("quiz answer must identify exactly one option")
        if not self.question.strip():
            raise ValueError("quiz question must not be empty")
        if not self.explanation.strip():
            raise ValueError("quiz explanation must not be empty")
        return self


class EvidenceNote(BaseModel):
    """Internal evidence uncertainty; never rendered verbatim as teaching prose."""

    model_config = ConfigDict(extra="forbid")
    claim: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    source_refs: list[str] = Field(default_factory=list)


class OmittedQuestion(BaseModel):
    """An auditable reason for not writing a question for a task objective."""

    model_config = ConfigDict(extra="forbid")
    objective_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class QuizDraft(BaseModel):
    """Structured model response for one knowledge unit's quiz call."""

    model_config = ConfigDict(extra="forbid")
    knowledge_unit_id: str
    target_objectives: list[str] = Field(
        default_factory=list, description="Assigned objective_id references, never objective text."
    )
    questions: list[QuizQuestion] = Field(default_factory=list)
    omitted_questions: list[OmittedQuestion] = Field(default_factory=list)


class QuizArtifact(ArtifactBase):
    """Versioned, independently persisted quiz artifact for one unit."""

    content_type: Literal["quiz"] = "quiz"
    knowledge_unit_ids: list[str] = Field(default_factory=list)
    target_objectives: list[str] = Field(
        default_factory=list, description="Assigned objective_id references, never objective text."
    )
    questions: list[QuizQuestion] = Field(default_factory=list)
    omitted_questions: list[OmittedQuestion] = Field(default_factory=list)
    task_id: str | None = None
    context_pack_id: str | None = None
    prompt_version: str | None = None
    generation_metadata: dict[str, Any] = Field(default_factory=dict)
    raw_response: str = ""
    generation_error: str | None = None

    @property
    def question_count(self) -> int:
        """Derived from the accepted questions, never supplied by a provider."""
        return len(self.questions)


QuizItem = QuizQuestion


QuizSetArtifact = QuizArtifact


QuizArtifactDraft = QuizDraft


# Resolve local forward references after all contracts are defined.
QuizQuestion.model_rebuild()
EvidenceNote.model_rebuild()
OmittedQuestion.model_rebuild()
QuizDraft.model_rebuild()
QuizArtifact.model_rebuild()
