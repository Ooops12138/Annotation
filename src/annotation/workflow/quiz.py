"""Traceable quiz generation and deterministic quality gates.

Quiz generation is deliberately separate from prose generation.  One call
produces a small quiz set for one knowledge unit, while each item carries the
objective and source references needed by the review and rendering layers.
"""

from __future__ import annotations

from dataclasses import dataclass

import json
import hashlib
import logging
from annotation.token_counting import count_tokens
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from annotation.domain.artifacts import (
    ContextPack,
    ContentArtifact,
    ContextExcerpt,
    RetrievalCall,
    ContentTask,
    KnowledgeUnit,
    LearningBlueprint,
    QuizArtifact,
    QuizDraft,
    QuizQuestion,
    ReviewIssue,
    SourceBlock,
)
from annotation.prompt_loader import load_prompt
from annotation.providers.models import ModelProvider, ProviderError, StructuredGenerationRequest
from annotation.workflow.content import render_context_pack
from annotation.config import model_max_output_tokens
from annotation.workflow.models import QuizAgentStep
from annotation.workflow.content_support import markdown_formula_format_issues


QUIZ_PROMPT_VERSION = "quiz_agent_step:v1"
logger = logging.getLogger(__name__)
# There is intentionally no default or minimum quiz size.  The agent decides
# how many evidence-supported items are useful for a unit, including zero.


class QuizCheckResult(BaseModel):
    """Deterministic validation result for one persisted quiz artifact."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "blocked"]
    issues: list[ReviewIssue] = Field(default_factory=list)
    valid_question_ids: list[str] = Field(default_factory=list)


class QuizCoverageEntry(BaseModel):
    """One auditable knowledge-unit row in the quiz coverage matrix."""

    model_config = ConfigDict(extra="forbid")

    knowledge_unit_id: str
    quiz_artifact_id: str
    question_ids: list[str] = Field(default_factory=list)
    question_count: int = Field(default=0, ge=0)
    target_objectives: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    valid_question_count: int = Field(default=0, ge=0)


class QuizCoverageReport(BaseModel):
    """Coverage gate for all units in a blueprint.

    The matrix records the agent's selected question count.  There is no
    question-count lower bound: objective gaps and a missing/empty quiz set are
    warnings, while invalid structure, answers, source mappings, or blocked
    artifacts remain blocking.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["passed", "blocked"]
    matrix: list[QuizCoverageEntry] = Field(default_factory=list)
    issues: list[ReviewIssue] = Field(default_factory=list)
    missing_unit_ids: list[str] = Field(default_factory=list)
    objective_gaps: dict[str, list[str]] = Field(default_factory=dict)
    invalid_question_ids: list[str] = Field(default_factory=list)


def _issue(
    issue_id: str,
    *,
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
    ],
    severity: Literal["info", "warning", "blocking"],
    message: str,
    target_id: str | None = None,
    source_refs: Iterable[str] = (),
    suggested_action: str | None = None,
) -> ReviewIssue:
    return ReviewIssue(
        issue_id=issue_id,
        category=category,
        severity=severity,
        layer="structure",
        message=message,
        target_id=target_id,
        source_refs=list(source_refs),
        suggested_action=suggested_action,
    )


def _dedupe(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(str(value) for value in values if str(value).strip()))


def _dedupe_issues(issues: Iterable[ReviewIssue]) -> list[ReviewIssue]:
    result: list[ReviewIssue] = []
    seen: set[str] = set()
    for issue in issues:
        if issue.issue_id not in seen:
            result.append(issue)
            seen.add(issue.issue_id)
    return result


def _valid_source_set(
    *,
    valid_source_refs: Iterable[str] | None,
    context_pack: ContextPack | None,
) -> set[str] | None:
    if valid_source_refs is not None:
        return {str(ref).strip() for ref in valid_source_refs if str(ref).strip()}
    if context_pack is None:
        return None
    refs = [*context_pack.selected_source_refs, *context_pack.source_refs]
    refs.extend(excerpt.source_ref for excerpt in context_pack.excerpts)
    return {str(ref).strip() for ref in refs if str(ref).strip()}


def _context_refs(context_pack: ContextPack) -> list[str]:
    """Return the pack's explicit and excerpt refs in stable first-seen order."""

    return _dedupe(
        [
            *context_pack.selected_source_refs,
            *context_pack.source_refs,
            *(excerpt.source_ref for excerpt in context_pack.excerpts),
        ]
    )


def _quiz_formula_format_issue(value: str) -> str | None:
    """Apply the same Markdown format checks as learner-facing prose."""
    issues = markdown_formula_format_issues("quiz-field", str(value or ""))
    return issues[0] if issues else None


@dataclass(frozen=True)
class QuizValidationContext:
    unit: KnowledgeUnit | None
    unit_id: str | None
    objective_set: set[str]
    source_set: set[str] | None
    context_source_set: set[str] | None


def _validate_quiz_header(
    artifact: QuizArtifact, context: QuizValidationContext, context_pack: ContextPack | None
) -> list[ReviewIssue]:
    unit = context.unit
    unit_id = context.unit_id
    objective_set = context.objective_set
    source_set = context.source_set
    context_source_set = context.context_source_set
    issues: list[ReviewIssue] = []
    for index, omission in enumerate(artifact.omitted_questions):
        if unit is not None and omission.objective_id not in objective_set:
            issues.append(
                _issue(
                    f"quiz-invalid-omission-{artifact.artifact_id}-{index}",
                    category="coverage",
                    severity="blocking",
                    message="省略题目的目标不属于当前任务。",
                    target_id=artifact.artifact_id,
                )
            )
    # The chapter source set proves that a ref exists, while the ContextPack
    # set enforces the narrower "use only this call's evidence" boundary.

    if artifact.content_type != "quiz":
        issues.append(
            _issue(
                f"quiz-invalid-content-type-{artifact.artifact_id}",
                category="logic",
                severity="blocking",
                message="题目 artifact 的 content_type 必须为 quiz。",
                target_id=artifact.artifact_id,
            )
        )
    if not artifact.task_id:
        issues.append(
            _issue(
                f"quiz-missing-task-{artifact.artifact_id}",
                category="coverage",
                severity="blocking",
                message="题目 artifact 缺少 task_id，无法回溯生成任务。",
                target_id=artifact.artifact_id,
            )
        )
    if not artifact.context_pack_id:
        issues.append(
            _issue(
                f"quiz-missing-context-pack-{artifact.artifact_id}",
                category="source",
                severity="blocking",
                message="题目 artifact 缺少 context_pack_id，无法确认其证据边界。",
                target_id=artifact.artifact_id,
            )
        )
    if not artifact.prompt_version:
        issues.append(
            _issue(
                f"quiz-missing-prompt-version-{artifact.artifact_id}",
                category="logic",
                severity="blocking",
                message="题目 artifact 缺少 prompt_version，无法复现生成契约。",
                target_id=artifact.artifact_id,
            )
        )
    if len(artifact.knowledge_unit_ids) != 1:
        issues.append(
            _issue(
                f"quiz-invalid-unit-count-{artifact.artifact_id}",
                category="coverage",
                severity="blocking",
                message="一个 quiz artifact 必须且只能对应一个知识单元。",
                target_id=artifact.artifact_id,
            )
        )
    if unit_id and artifact.knowledge_unit_ids and artifact.knowledge_unit_ids != [unit_id]:
        issues.append(
            _issue(
                f"quiz-unit-mismatch-{artifact.artifact_id}",
                category="coverage",
                severity="blocking",
                message="quiz artifact 的知识单元映射与任务单元不一致。",
                target_id=artifact.artifact_id,
            )
        )
    if not artifact.target_objectives:
        issues.append(
            _issue(
                f"quiz-missing-objectives-{artifact.artifact_id}",
                category="coverage",
                severity="warning",
                message="题目 artifact 未声明覆盖的学习目标。",
                target_id=artifact.artifact_id,
                suggested_action="补充题目覆盖的蓝图学习目标。",
            )
        )
    elif unit is not None:
        invalid_artifact_objectives = [
            objective for objective in artifact.target_objectives if objective not in objective_set
        ]
        if invalid_artifact_objectives:
            issues.append(
                _issue(
                    f"quiz-invalid-artifact-objectives-{artifact.artifact_id}",
                    category="coverage",
                    severity="blocking",
                    message=f"题目 artifact 声明了不存在的学习目标：{'、'.join(invalid_artifact_objectives)}。",
                    target_id=artifact.artifact_id,
                    suggested_action="只引用当前知识单元中稳定的 objective_id。",
                )
            )

    # An empty agent-selected quiz has no learner-facing claim that needs a
    # source.  Non-empty sets still require artifact-level evidence.
    if artifact.questions and not artifact.source_refs:
        issues.append(
            _issue(
                f"quiz-missing-artifact-sources-{artifact.artifact_id}",
                category="source",
                severity="blocking",
                message="题目 artifact 缺少教材来源引用。",
                target_id=artifact.artifact_id,
                suggested_action="为题目和解析补充 ContextPack 中的精确 source_ref。",
            )
        )
    elif source_set is not None or context_source_set is not None:
        invalid_artifact_refs = [
            ref
            for ref in artifact.source_refs
            if (source_set is not None and ref not in source_set)
            or (context_source_set is not None and ref not in context_source_set)
        ]
        if invalid_artifact_refs:
            issues.append(
                _issue(
                    f"quiz-invalid-artifact-sources-{artifact.artifact_id}",
                    category="source",
                    severity="blocking",
                    message=f"题目 artifact 包含无法回溯的来源：{'、'.join(invalid_artifact_refs)}。",
                    target_id=artifact.artifact_id,
                    source_refs=invalid_artifact_refs,
                )
            )

    if artifact.generation_error:
        issues.append(
            _issue(
                f"quiz-generation-error-{artifact.artifact_id}",
                category="logic",
                severity="blocking",
                message=f"题目生成失败：{artifact.generation_error}",
                target_id=artifact.artifact_id,
                suggested_action="保留原始响应并重新生成该知识单元的题目 artifact。",
            )
        )
    if context_pack is not None and context_pack.knowledge_unit_id != unit_id:
        issues.append(
            _issue(
                f"quiz-context-pack-unit-mismatch-{artifact.artifact_id}",
                category="coverage",
                severity="blocking",
                message="题目 artifact 的 ContextPack 未绑定到当前知识单元。",
                target_id=artifact.artifact_id,
            )
        )
    if context_pack is not None and artifact.task_id and context_pack.task_id != artifact.task_id:
        issues.append(
            _issue(
                f"quiz-context-pack-task-mismatch-{artifact.artifact_id}",
                category="coverage",
                severity="blocking",
                message="题目 artifact 的 task_id 与 ContextPack 不一致。",
                target_id=artifact.artifact_id,
            )
        )

    return issues


def _validate_quiz_question_evidence(
    artifact: QuizArtifact,
    question: QuizQuestion,
    context: QuizValidationContext,
    options: list[str],
) -> list[ReviewIssue]:
    unit = context.unit
    unit_id = context.unit_id
    objective_set = context.objective_set
    source_set = context.source_set
    context_source_set = context.context_source_set
    question_id = question.question_id or "unknown"
    question_issues: list[ReviewIssue] = []
    for field_name, field_value in (
        ("question", question.question),
        *(("option", option) for option in options),
        ("answer", question.answer),
        ("explanation", question.explanation),
    ):
        formula_issue = _quiz_formula_format_issue(field_value)
        if formula_issue:
            question_issues.append(
                _issue(
                    f"quiz-invalid-formula-format-{artifact.artifact_id}-{question_id}-{field_name}",
                    category="formula",
                    severity="blocking",
                    message=f"题目{field_name} {formula_issue}。所有公式必须使用 `$...$` Markdown 数学定界符。",
                    target_id=question_id,
                    suggested_action="将公式改写为 LaTeX 并放入 `$...$`，然后重新生成该题。",
                )
            )
    if not question.source_refs:
        question_issues.append(
            _issue(
                f"quiz-question-missing-sources-{artifact.artifact_id}-{question_id}",
                category="source",
                severity="blocking",
                message="题目缺少教材来源引用。",
                target_id=question_id,
                suggested_action="为题干和解析补充 ContextPack 中的精确 source_ref。",
            )
        )
    elif source_set is not None or context_source_set is not None:
        invalid_refs = [
            ref
            for ref in question.source_refs
            if (source_set is not None and ref not in source_set)
            or (context_source_set is not None and ref not in context_source_set)
        ]
        if invalid_refs:
            question_issues.append(
                _issue(
                    f"quiz-question-invalid-sources-{artifact.artifact_id}-{question_id}",
                    category="source",
                    severity="blocking",
                    message=f"题目引用了无法回溯的来源：{'、'.join(invalid_refs)}。",
                    target_id=question_id,
                    source_refs=invalid_refs,
                )
            )
    return question_issues


def _validate_quiz_question(
    artifact: QuizArtifact,
    question: QuizQuestion,
    context: QuizValidationContext,
    seen_question_ids: set[str],
) -> list[ReviewIssue]:
    unit = context.unit
    unit_id = context.unit_id
    objective_set = context.objective_set
    source_set = context.source_set
    context_source_set = context.context_source_set
    question_issues: list[ReviewIssue] = []
    question_id = question.question_id or "unknown"
    if not question.question_id.strip():
        question_issues.append(
            _issue(
                f"quiz-empty-question-id-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="题目 question_id 不能为空。",
                target_id=question_id,
            )
        )
    if not question.knowledge_unit_id.strip():
        question_issues.append(
            _issue(
                f"quiz-empty-question-unit-{artifact.artifact_id}-{question_id}",
                category="coverage",
                severity="blocking",
                message="题目 knowledge_unit_id 不能为空。",
                target_id=question_id,
            )
        )
    if question_id in seen_question_ids:
        question_issues.append(
            _issue(
                f"quiz-duplicate-question-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="题目 question_id 必须唯一。",
                target_id=question_id,
            )
        )
    seen_question_ids.add(question_id)
    if unit_id and question.knowledge_unit_id != unit_id:
        question_issues.append(
            _issue(
                f"quiz-question-unit-mismatch-{artifact.artifact_id}-{question_id}",
                category="coverage",
                severity="blocking",
                message="题目映射到了错误的知识单元。",
                target_id=question_id,
            )
        )
    if not question.target_objectives:
        question_issues.append(
            _issue(
                f"quiz-question-missing-objective-{artifact.artifact_id}-{question_id}",
                category="coverage",
                severity="warning",
                message="题目未声明覆盖的学习目标。",
                target_id=question_id,
                suggested_action="补充该题对应的蓝图学习目标；目标缺口本轮不单独阻塞发布。",
            )
        )
    elif unit is not None:
        invalid_objectives = [
            objective for objective in question.target_objectives if objective not in objective_set
        ]
        if invalid_objectives:
            question_issues.append(
                _issue(
                    f"quiz-invalid-objective-{artifact.artifact_id}-{question_id}",
                    category="coverage",
                    severity="blocking",
                    message=f"题目声明了不存在的学习目标：{'、'.join(invalid_objectives)}。",
                    target_id=question_id,
                    suggested_action="将 target_objectives 限定为该知识单元的学习目标。",
                )
            )
    options = list(question.options or [])
    if len(options) < 2:
        question_issues.append(
            _issue(
                f"quiz-too-few-options-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="单选题至少需要两个选项。",
                target_id=question_id,
            )
        )
    if len(set(options)) != len(options):
        question_issues.append(
            _issue(
                f"quiz-duplicate-options-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="单选题选项必须互不重复，答案才能唯一。",
                target_id=question_id,
            )
        )
    if question.answer not in options or options.count(question.answer) != 1:
        question_issues.append(
            _issue(
                f"quiz-invalid-answer-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="答案必须属于选项且只能对应一个选项。",
                target_id=question_id,
                suggested_action="修订选项或答案后重新生成题目 artifact。",
            )
        )
    if not question.question.strip():
        question_issues.append(
            _issue(
                f"quiz-empty-question-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="题干不能为空。",
                target_id=question_id,
            )
        )
    if not question.explanation.strip():
        question_issues.append(
            _issue(
                f"quiz-empty-explanation-{artifact.artifact_id}-{question_id}",
                category="logic",
                severity="blocking",
                message="答案解析不能为空。",
                target_id=question_id,
            )
        )
    question_issues.extend(_validate_quiz_question_evidence(artifact, question, context, options))
    return question_issues


def validate_quiz_artifact(
    artifact: QuizArtifact,
    *,
    unit: KnowledgeUnit | None = None,
    context_pack: ContextPack | None = None,
    valid_source_refs: Iterable[str] | None = None,
) -> QuizCheckResult:
    """Validate structure, evidence and objective mappings without repair."""
    unit_id = (
        unit.artifact_id
        if unit
        else (artifact.knowledge_unit_ids[0] if artifact.knowledge_unit_ids else None)
    )
    objective_set = set(unit.objective_ids) if unit else set()
    source_set = _valid_source_set(valid_source_refs=valid_source_refs, context_pack=None)
    context_source_set = _valid_source_set(valid_source_refs=None, context_pack=context_pack)
    context = QuizValidationContext(unit, unit_id, objective_set, source_set, context_source_set)
    issues = _validate_quiz_header(artifact, context, context_pack)
    valid_ids: list[str] = []
    seen_question_ids: set[str] = set()
    for question in artifact.questions:
        question_issues = _validate_quiz_question(artifact, question, context, seen_question_ids)
        issues.extend(question_issues)
        if not any(issue.severity == "blocking" for issue in question_issues):
            valid_ids.append(question.question_id or "unknown")
    issues = _dedupe_issues([*artifact.issues, *issues])
    if artifact.status == "blocked" and not any(issue.severity == "blocking" for issue in issues):
        issues.append(
            _issue(
                f"quiz-artifact-blocked-{artifact.artifact_id}",
                category="logic",
                severity="blocking",
                message="题目 artifact 已标记为 blocked，不能进入发布文档。",
                target_id=artifact.artifact_id,
            )
        )
    status: Literal["accepted", "blocked"] = (
        "blocked" if any(issue.severity == "blocking" for issue in issues) else "accepted"
    )
    return QuizCheckResult(status=status, issues=issues, valid_question_ids=valid_ids)


def build_quiz_coverage_matrix(
    artifacts: Iterable[QuizArtifact],
) -> dict[str, list[dict[str, Any]]]:
    """Build a deterministic ``knowledge_unit_id -> artifact -> evidence`` map."""

    matrix: dict[str, list[dict[str, Any]]] = {}
    ordered_artifacts = sorted(artifacts, key=lambda item: item.artifact_id)
    for artifact in ordered_artifacts:
        unit_ids = artifact.knowledge_unit_ids or [""]
        question_ids = [question.question_id for question in artifact.questions]
        objectives = _dedupe(
            [
                *artifact.target_objectives,
                *(
                    objective
                    for question in artifact.questions
                    for objective in question.target_objectives
                ),
            ]
        )
        refs = _dedupe(
            [
                *artifact.source_refs,
                *(ref for question in artifact.questions for ref in question.source_refs),
            ]
        )
        for unit_id in unit_ids:
            matrix.setdefault(unit_id, []).append(
                {
                    "knowledge_unit_id": unit_id,
                    "quiz_artifact_id": artifact.artifact_id,
                    "question_ids": question_ids,
                    "question_count": artifact.question_count,
                    "target_objectives": objectives,
                    "source_refs": refs,
                }
            )
    return matrix


def validate_quiz_coverage(
    artifacts: Iterable[QuizArtifact],
    blueprint: LearningBlueprint | Iterable[KnowledgeUnit],
    *,
    context_packs: Mapping[str, ContextPack] | None = None,
    valid_source_refs: Iterable[str] | None = None,
) -> QuizCoverageReport:
    """Check question structure, evidence and learning-objective coverage."""

    units = list(
        blueprint.knowledge_units if isinstance(blueprint, LearningBlueprint) else blueprint
    )
    artifacts_list = list(artifacts)
    matrix_dict = build_quiz_coverage_matrix(artifacts_list)
    matrix: list[QuizCoverageEntry] = []
    issues: list[ReviewIssue] = []
    missing_units: list[str] = []
    objective_gaps: dict[str, list[str]] = {}
    invalid_question_ids: list[str] = []
    known_units = {unit.artifact_id: unit for unit in units}
    artifacts_by_id = {artifact.artifact_id: artifact for artifact in artifacts_list}
    seen_question_ids: set[str] = set()
    checks: dict[str, QuizCheckResult] = {}

    for artifact in sorted(artifacts_list, key=lambda item: item.artifact_id):
        unit = (
            known_units.get(artifact.knowledge_unit_ids[0]) if artifact.knowledge_unit_ids else None
        )
        pack = (
            context_packs.get(artifact.context_pack_id)
            if context_packs and artifact.context_pack_id
            else None
        )
        check = validate_quiz_artifact(
            artifact,
            unit=unit,
            context_pack=pack,
            valid_source_refs=valid_source_refs,
        )
        if context_packs is not None and (not artifact.context_pack_id or pack is None):
            check.issues = _dedupe_issues(
                [
                    *check.issues,
                    _issue(
                        f"quiz-unknown-context-pack-{artifact.artifact_id}",
                        category="source",
                        severity="blocking",
                        message="题目 artifact 引用了不存在的 ContextPack。",
                        target_id=artifact.artifact_id,
                        suggested_action="使用本次任务实际生成的 context_pack_id 重新生成题目。",
                    ),
                ]
            )
            check.status = "blocked"
        checks[artifact.artifact_id] = check
        issues.extend(check.issues)
        for question_id in (question.question_id for question in artifact.questions):
            if question_id in seen_question_ids:
                issues.append(
                    _issue(
                        f"quiz-duplicate-question-global-{question_id}",
                        category="logic",
                        severity="blocking",
                        message="不同 quiz artifact 不能复用同一个 question_id。",
                        target_id=question_id,
                    )
                )
            seen_question_ids.add(question_id)
        invalid_question_ids.extend(
            question.question_id
            for question in artifact.questions
            if question.question_id not in check.valid_question_ids
        )

    for unit in units:
        entries = matrix_dict.get(unit.artifact_id, [])
        if not entries:
            missing_units.append(unit.artifact_id)
            issues.append(
                _issue(
                    f"quiz-missing-unit-{unit.artifact_id}",
                    category="coverage",
                    severity="warning",
                    message=f"知识单元“{unit.title}”没有 quiz artifact；题量由 Agent 自主决定。",
                    target_id=unit.artifact_id,
                    suggested_action="若该单元需要练习，再生成带教材依据的单选题；不要为凑数补题。",
                )
            )
            continue
        # Only objectives attached to valid learner-facing questions count as
        # covered.  Artifact-level declarations are retained in the matrix
        # for audit, but cannot claim coverage when the question array is empty
        # or its items failed validation.
        covered_objectives = _dedupe(
            objective
            for entry in entries
            for question in artifacts_by_id[entry["quiz_artifact_id"]].questions
            if question.question_id in checks[entry["quiz_artifact_id"]].valid_question_ids
            for objective in question.target_objectives
        )
        gaps = [
            objective for objective in unit.objective_ids if objective not in covered_objectives
        ]
        if gaps:
            objective_gaps[unit.artifact_id] = gaps
            issues.append(
                _issue(
                    f"quiz-objective-gap-{unit.artifact_id}",
                    category="coverage",
                    severity="warning",
                    message=f"知识单元“{unit.title}”仍有学习目标未被题目声明覆盖：{'；'.join(gaps)}。",
                    target_id=unit.artifact_id,
                    suggested_action="后续补题时覆盖缺口；本轮目标缺口不单独阻塞发布。",
                )
            )
        for entry in entries:
            artifact_check = checks[entry["quiz_artifact_id"]]
            matrix.append(
                QuizCoverageEntry(
                    **entry,
                    valid_question_count=len(artifact_check.valid_question_ids),
                )
            )

    # Artifacts pointing outside the blueprint are not silently ignored.
    for artifact in artifacts_list:
        unknown_ids = [
            unit_id for unit_id in artifact.knowledge_unit_ids if unit_id not in known_units
        ]
        if unknown_ids:
            issues.append(
                _issue(
                    f"quiz-unknown-unit-{artifact.artifact_id}",
                    category="coverage",
                    severity="blocking",
                    message=f"题目 artifact 指向不存在的知识单元：{'、'.join(unknown_ids)}。",
                    target_id=artifact.artifact_id,
                )
            )

    issues = _dedupe_issues(issues)
    return QuizCoverageReport(
        status="blocked" if any(issue.severity == "blocking" for issue in issues) else "passed",
        matrix=matrix,
        issues=issues,
        missing_unit_ids=missing_units,
        objective_gaps=objective_gaps,
        invalid_question_ids=_dedupe(invalid_question_ids),
    )


def unit_context(unit: KnowledgeUnit) -> str:
    return json.dumps(
        {
            "knowledge_unit_id": unit.artifact_id,
            "title": unit.title,
            "learning_objectives": unit.objective_context(),
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def build_quiz_prompt(
    task: ContentTask,
    unit: KnowledgeUnit,
    context_pack: ContextPack,
    *,
    revision_feedback: Iterable[str] = (),
    accepted_content: ContentArtifact | None = None,
) -> str:
    """Render the bounded prompt for one quiz structured call."""

    feedback = list(revision_feedback)
    decision = {
        "quiz_count": task.quiz_count,
        "instruction": (
            f"Generate exactly {task.quiz_count} questions."
            if task.quiz_count is not None
            else "No fixed question count; decide from objectives and textbook evidence."
        ),
        "acceptance_criteria": list(task.acceptance_criteria),
    }
    return load_prompt(
        "generate_quiz_artifact",
        KNOWLEDGE_UNIT_CONTEXT=unit_context(unit),
        CONTEXT_PACK=render_context_pack(context_pack),
        TARGET_OBJECTIVES=json.dumps(unit.objective_context(), ensure_ascii=False),
        COURSE_ARCHITECT_DECISION=json.dumps(decision, ensure_ascii=False, indent=2),
        REVISION_FEEDBACK=(
            "### Required revision\n\nThe previous quiz failed deterministic validation. "
            "Correct every issue below and return a complete replacement JSON object:\n\n"
            + "\n".join(f"- {message}" for message in feedback)
            if feedback
            else ""
        ),
        ACCEPTED_CONTENT=accepted_content_context(accepted_content),
    )


def accepted_content_context(content: ContentArtifact | None) -> str:
    if content is None:
        return "No accepted explanation was supplied. Do not assume additional teaching coverage."
    return json.dumps(
        {
            "artifact_id": content.artifact_id,
            "title": content.title,
            "content": content.content,
            "callouts": content.metadata.get("callouts", []),
        },
        ensure_ascii=False,
    )


def quiz_draft_issues(
    draft: QuizDraft, task: ContentTask, unit: KnowledgeUnit, artifact_id: str
) -> list[ReviewIssue]:
    """The same response-binding and count rules apply to every generation route."""
    issues = []
    if draft.knowledge_unit_id != unit.artifact_id:
        issues.append(
            _issue(
                f"quiz-draft-unit-mismatch-{artifact_id}",
                category="coverage",
                severity="blocking",
                message="题目生成响应的 knowledge_unit_id 与当前任务单元不一致。",
                target_id=artifact_id,
            )
        )
    if task.quiz_count is not None and len(draft.questions) != task.quiz_count:
        issues.append(
            _issue(
                f"quiz-count-mismatch-{artifact_id}",
                category="coverage",
                severity="blocking",
                message=f"题目数量与课程架构师指定不一致：期望 {task.quiz_count}，实际 {len(draft.questions)}。",
                target_id=artifact_id,
            )
        )
    return issues


def _response_metadata(response: Any) -> dict[str, Any]:
    return {
        "provider": getattr(response, "provider", "unknown"),
        "model": getattr(response, "model", "unknown"),
        "base_url": getattr(response, "base_url", None),
        "config_version": getattr(response, "config_version", "unknown"),
        "duration_ms": getattr(response, "duration_ms", 0),
        "usage": dict(getattr(response, "usage", {}) or {}),
    }


def _apply_quiz_search(
    *,
    task: ContentTask,
    unit: KnowledgeUnit,
    context_pack: ContextPack,
    retrieval_service: Any | None,
    semantic_blocks: Iterable[SourceBlock] = (),
    decision: Any,
) -> ContextPack:
    """Let the exercise agent request additional textbook evidence."""

    if retrieval_service is None:
        return context_pack
    if decision.action == "use_context":
        return context_pack
    excerpts = list(context_pack.excerpts)
    seen = {item.chunk_ref or item.source_ref for item in excerpts}
    calls = list(context_pack.retrieval_calls)
    refs = list(context_pack.source_refs)
    used_tokens = sum(count_tokens(excerpt.text) for excerpt in excerpts)
    blocks = {block.source_ref: block for block in semantic_blocks}
    for query in decision.textbook_queries:
        result = retrieval_service.search(
            query.strip(), source="textbook", mode=decision.textbook_mode, limit=5
        )
        returned: list[ContextExcerpt] = []
        for item in getattr(result, "evidence", ()):
            ref = getattr(item, "source_ref", None)
            if not ref:
                continue
            block = blocks.get(ref)
            raw_refs = list(block.source_refs or [ref]) if block else [ref]
            excerpt = ContextExcerpt(
                source_ref=raw_refs[0],
                page_number=max(1, int(getattr(item, "page_number", 1) or 1)),
                block_index=max(0, int(getattr(item, "block_index", 0) or 0)),
                text=str(getattr(item, "text", "") or getattr(item, "excerpt", "")),
                source_refs=raw_refs,
                chunk_ref=ref
                if block and block.run_metadata.get("chunk_type") == "semantic"
                else None,
            )
            returned.append(excerpt)
            key = excerpt.chunk_ref or excerpt.source_ref
            if (
                key not in seen
                and excerpt.text.strip()
                and used_tokens + count_tokens(excerpt.text) <= context_pack.input_budget_tokens
            ):
                excerpts.append(excerpt)
                used_tokens += count_tokens(excerpt.text)
                seen.add(key)
                refs.extend(source_ref for source_ref in raw_refs if source_ref not in refs)
        calls.append(
            RetrievalCall(
                call_id=f"quiz-{task.task_id}-{len(calls) + 1:03d}",
                tool_name=str(getattr(result, "skill_name", "textbook-search")),
                tool_version=str(getattr(result, "skill_version", "unknown")),
                query=query,
                limit=5,
                status=str(
                    getattr(
                        getattr(result, "status", None),
                        "value",
                        getattr(result, "status", "unknown"),
                    )
                ),
                metadata=dict(getattr(result, "metadata", {}) or {}),
                error_code=getattr(
                    getattr(result, "error_code", None),
                    "value",
                    getattr(result, "error_code", None),
                ),
                returned_excerpts=returned,
                selected_source_refs=_dedupe(
                    ref for excerpt in returned for ref in excerpt.source_refs
                ),
            )
        )
    return context_pack.model_copy(
        update={
            "excerpts": excerpts,
            "source_refs": refs,
            "selected_source_refs": list(
                dict.fromkeys([*context_pack.selected_source_refs, *refs])
            ),
            "retrieved_source_refs": list(
                dict.fromkeys([*context_pack.retrieved_source_refs, *refs])
            ),
            "retrieval_calls": calls,
            "estimated_input_tokens": sum(count_tokens(excerpt.text) for excerpt in excerpts),
            "source_snapshot": hashlib.sha256(
                "|".join(
                    f"{excerpt.chunk_ref or excerpt.source_ref}:{excerpt.text}:{','.join(excerpt.source_refs)}"
                    for excerpt in excerpts
                ).encode("utf-8")
            ).hexdigest(),
        }
    )


def blocked_quiz_artifact(
    *,
    task: ContentTask,
    unit: KnowledgeUnit,
    context_pack: ContextPack,
    run_id: str | None = None,
    provider_name: str = "unknown",
    raw_response: str = "",
    error: str,
    generation_metadata: Mapping[str, Any] | None = None,
) -> QuizArtifact:
    """Create an immutable-by-convention blocked artifact retaining failure data."""

    artifact = QuizArtifact(
        artifact_id=f"quiz-{task.task_id}",
        run_id=run_id or task.run_id,
        version=1,
        status="blocked",
        source_refs=_context_refs(context_pack),
        created_by=f"provider:{provider_name}",
        knowledge_unit_ids=[unit.artifact_id],
        target_objectives=list(unit.objective_ids),
        task_id=task.task_id,
        context_pack_id=context_pack.context_pack_id,
        prompt_version=QUIZ_PROMPT_VERSION,
        generation_metadata=dict(generation_metadata or {}),
        raw_response=raw_response,
        generation_error=error,
    )
    check = validate_quiz_artifact(
        artifact,
        unit=unit,
        context_pack=context_pack,
    )
    artifact.issues = _dedupe_issues(check.issues)
    return artifact


def generate_quiz_artifact(
    provider: ModelProvider,
    *,
    task: ContentTask,
    unit: KnowledgeUnit,
    context_pack: ContextPack,
    run_id: str | None = None,
    max_attempts: int = 2,
    retrieval_service: Any | None = None,
    semantic_blocks: Iterable[SourceBlock] = (),
    accepted_content: ContentArtifact | None = None,
) -> QuizArtifact:
    """Generate, hard-check, and revise one quiz set within a bounded loop."""
    provider_name = str(getattr(provider, "provider", "unknown"))
    if task.quiz_count == 0:
        return QuizArtifact(
            artifact_id=f"quiz-{task.task_id}",
            run_id=run_id or task.run_id,
            version=1,
            status="accepted",
            source_refs=[],
            created_by=f"provider:{provider_name}",
            knowledge_unit_ids=[unit.artifact_id],
            target_objectives=list(unit.objective_ids),
            questions=[],
            task_id=task.task_id,
            context_pack_id=context_pack.context_pack_id,
            prompt_version=QUIZ_PROMPT_VERSION,
            generation_metadata={"question_count": 0, "stop_reason": "not_requested"},
        )
    attempts: list[dict[str, Any]] = []
    feedback: list[str] = []
    last: QuizArtifact | None = None
    for attempt in range(1, max(1, max_attempts) + 1):
        prompt = load_prompt(
            "quiz_agent_step",
            CAPABILITIES=json.dumps(getattr(retrieval_service, "available_modes", [])),
            UNIT=json.dumps(unit_context(unit), ensure_ascii=False),
            CONTEXT=render_context_pack(context_pack),
            QUIZ_PROMPT=build_quiz_prompt(
                task,
                unit,
                context_pack,
                revision_feedback=feedback,
                accepted_content=accepted_content,
            ),
        )
        metadata: dict[str, Any] = {
            "agent": "generate_quiz_artifact",
            "task_id": task.task_id,
            "context_pack_id": context_pack.context_pack_id,
            "attempt": attempt,
            "stage": "initial" if attempt == 1 else "revision",
        }
        raw_response = ""
        try:
            response = provider.generate_structured(
                StructuredGenerationRequest(
                    prompt=prompt,
                    schema=QuizAgentStep,
                    context={"unit": unit, "context_pack": context_pack, "task": task},
                    max_output_tokens=min(
                        3500,
                        model_max_output_tokens(),
                        getattr(getattr(provider, "capabilities", None), "max_output_tokens", 3500)
                        or 3500,
                    ),
                    metadata=metadata,
                )
            )
            raw_response = str(getattr(response, "raw_text", "") or "")
            step = QuizAgentStep.model_validate(response.value.model_dump(mode="python"))
            if step.action == "search":
                context_pack = _apply_quiz_search(
                    task=task,
                    unit=unit,
                    context_pack=context_pack,
                    retrieval_service=retrieval_service,
                    decision=step,
                    semantic_blocks=semantic_blocks,
                )
                feedback = []
                continue
            draft = QuizDraft.model_validate(step.draft.model_dump(mode="python"))
            metadata.update(_response_metadata(response))
            raw_response = raw_response or draft.model_dump_json()
            count = len(draft.questions)
            metadata["question_count"] = count
            metadata["question_count_source"] = "derived_from_questions"
            artifact = QuizArtifact(
                artifact_id=f"quiz-{task.task_id}",
                run_id=run_id or task.run_id,
                version=1,
                status="draft",
                source_refs=_context_refs(context_pack),
                created_by=f"provider:{metadata.get('provider', provider_name)}",
                knowledge_unit_ids=[unit.artifact_id],
                target_objectives=_dedupe(
                    [
                        *draft.target_objectives,
                        *(o for q in draft.questions for o in q.target_objectives),
                    ]
                ),
                questions=list(draft.questions),
                task_id=task.task_id,
                omitted_questions=list(draft.omitted_questions),
                context_pack_id=context_pack.context_pack_id,
                prompt_version=QUIZ_PROMPT_VERSION,
                generation_metadata={**metadata, "prompt": prompt},
                raw_response=raw_response,
            )
            artifact.issues.extend(quiz_draft_issues(draft, task, unit, artifact.artifact_id))
            check = validate_quiz_artifact(artifact, unit=unit, context_pack=context_pack)
            artifact.issues = _dedupe_issues([*artifact.issues, *check.issues])
            blocking = [issue for issue in artifact.issues if issue.severity == "blocking"]
            artifact.status = "blocked" if blocking else "accepted"
            attempts.append(
                {
                    "attempt": attempt,
                    "stage": metadata["stage"],
                    "prompt": prompt,
                    "raw_response": raw_response,
                    "status": artifact.status,
                    "issues": [i.model_dump(mode="json") for i in artifact.issues],
                }
            )
            artifact.generation_metadata["attempts"] = attempts
            artifact.generation_metadata["final_attempt"] = attempt
            last = artifact
            if artifact.status == "accepted":
                return artifact
            feedback = [issue.message for issue in blocking]
        except ProviderError as exc:
            last = blocked_quiz_artifact(
                task=task,
                unit=unit,
                context_pack=context_pack,
                run_id=run_id,
                provider_name=provider_name,
                raw_response=str(getattr(exc, "raw_output", "") or raw_response),
                error=str(exc),
                generation_metadata={
                    **metadata,
                    "error_category": getattr(exc, "category", "provider"),
                },
            )
            if not bool(
                getattr(exc, "retryable", False) or getattr(exc, "category", "provider") == "schema"
            ):
                return last
            feedback = [str(exc)]
        except Exception as exc:
            logger.exception("Unexpected quiz generation failure for %s", task.task_id)
            return blocked_quiz_artifact(
                task=task,
                unit=unit,
                context_pack=context_pack,
                run_id=run_id,
                provider_name=provider_name,
                raw_response=raw_response,
                error=str(exc),
                generation_metadata={**metadata, "error_category": "runtime"},
            )
    assert last is not None
    return last


# Compatibility aliases keep the contract discoverable to callers that use
# ``check_*``/``coverage_*`` naming while retaining one implementation.
check_quiz_artifact = validate_quiz_artifact
quiz_coverage_matrix = build_quiz_coverage_matrix
check_quiz_coverage = validate_quiz_coverage
build_coverage_matrix = build_quiz_coverage_matrix
coverage_matrix = build_quiz_coverage_matrix
quiz_coverage = validate_quiz_coverage
