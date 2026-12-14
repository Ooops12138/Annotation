"""Blueprint artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .base import ArtifactBase, ReviewIssue


class LearningObjective(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    objective_id: str = Field(min_length=1)
    text: str = Field(min_length=1)


def bind_learning_objectives(
    unit_id: str,
    values: list[str | LearningObjective | dict[str, str]],
    reserved_ids: set[str] | None = None,
) -> list[LearningObjective]:
    """Bind new text once; retain explicit identities regardless of wording/order."""
    reserved = set(reserved_ids or ())
    if not isinstance(values, list):
        raise ValueError("learning_objectives must be a list")
    normalized = [v if isinstance(v, str) else LearningObjective.model_validate(v) for v in values]
    reserved.update(v.objective_id for v in normalized if isinstance(v, LearningObjective))
    result: list[LearningObjective] = []
    next_index = 1
    for value in normalized:
        if isinstance(value, str):
            while f"{unit_id}-o{next_index}" in reserved:
                next_index += 1
            objective_id = f"{unit_id}-o{next_index}"
            reserved.add(objective_id)
            value = LearningObjective(objective_id=objective_id, text=value)
        else:
            value = LearningObjective.model_validate(value)
        result.append(value)
    if len({v.objective_id for v in result}) != len(result):
        raise ValueError("duplicate objective_id")
    return result


class KnowledgeUnit(ArtifactBase):
    title: str
    kind: Literal["concept", "formula", "theorem", "example", "skill"]
    learning_objectives: list[LearningObjective] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    external_prerequisites: list[str] = Field(default_factory=list)
    related_unit_ids: list[str] = Field(default_factory=list)
    structure_node_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def bind_legacy_objective_text(cls, data: Any) -> Any:
        if isinstance(data, dict) and "artifact_id" in data:
            data = dict(data)
            data["learning_objectives"] = bind_learning_objectives(
                data["artifact_id"], data.get("learning_objectives", [])
            )
        return data

    @property
    def objective_ids(self) -> list[str]:
        return [objective.objective_id for objective in self.learning_objectives]

    @property
    def objective_texts(self) -> list[str]:
        return [objective.text for objective in self.learning_objectives]

    def objective_context(self) -> list[dict[str, str]]:
        return [objective.model_dump(mode="json") for objective in self.learning_objectives]


class LearningBlueprint(ArtifactBase):
    objective_id_history: list[str] = Field(default_factory=list)
    title: str
    knowledge_units: list[KnowledgeUnit] = Field(default_factory=list)


class BlueprintCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["accepted", "needs_revision", "blocked"]
    issues: list["ReviewIssue"] = Field(default_factory=list)
    covered_kinds: list[str] = Field(default_factory=list)
    checked_unit_ids: list[str] = Field(default_factory=list)


# Resolve local forward references after all contracts are defined.
LearningObjective.model_rebuild()
KnowledgeUnit.model_rebuild()
LearningBlueprint.model_rebuild()
BlueprintCheckResult.model_rebuild()
