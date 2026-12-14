"""Source artifact contracts."""

from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from annotation.prompt_archive import PromptReference
from annotation.component_safety import validate_component_navigation

from .base import ArtifactBase


class SourceDocument(ArtifactBase):
    title: str
    locator: str
    warnings: list[str] = Field(default_factory=list)
    run_metadata: dict[str, Any] = Field(default_factory=dict)


class OCRCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    source_ref: str
    bbox: tuple[float, float, float, float]
    status: str
    recognizer: str
    text: str | None = None
    confidence: float | None = None
    warnings: list[str] = Field(default_factory=list)
    image_path: str | None = None


class FormulaCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str
    source_ref: str
    bbox: tuple[float, float, float, float]
    status: str
    recognizer: str
    latex: str | None = None
    confidence: float | None = None
    warnings: list[str] = Field(default_factory=list)
    image_path: str | None = None


class SourceBlock(ArtifactBase):
    source_ref: str
    document_id: str
    page_number: int = Field(ge=1)
    block_index: int = Field(ge=0)
    text: str
    text_hash: str
    parser_version: str
    bbox: tuple[float, float, float, float]
    raw_text: str = ""
    ocr_candidates: list[OCRCandidate] = Field(default_factory=list)
    formula_latex_candidates: list[FormulaCandidate] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    run_metadata: dict[str, Any] = Field(default_factory=dict)


# Resolve local forward references after all contracts are defined.
SourceDocument.model_rebuild()
OCRCandidate.model_rebuild()
FormulaCandidate.model_rebuild()
SourceBlock.model_rebuild()
