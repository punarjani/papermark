"""`ai_evaluate_submission` job (docs/01 §5.4, §6; ADR 0008).

Writes ONLY `ai_evaluations` rows (and reads what it needs). It has no code path that writes
`question_marks`, changes a session or touches results: suggestions become marks only through
a teacher's accept/modify request.

Flow: policy check (allow-list, hosted approval) → create one `running` row per question with
an active marking scheme → render pages → OCR (optional) → map questions to regions → per
question: transcribe (vision model) and grade against the rubric (text model) → strict
validation → `completed` or `failed`. Provider outages raise `AIUnavailable` so the job is
retried with back-off; the circuit breaker stops hammering a down server.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update

from app.ai.circuit import CIRCUIT
from app.ai.errors import AINotAllowed, AIOutputInvalid, AIUnavailable
from app.ai.pipeline.extract import Region, crop_regions, render_pages
from app.ai.pipeline.grade import QuestionTask, suggest
from app.ai.pipeline.segment import PageLines, normalize_label, regions_for
from app.ai.policy import check_provider
from app.ai.prompts.v1 import PROMPT_VERSION
from app.ai.providers.base import AIProviders
from app.ai.registry import build_providers
from app.config import Settings
from app.db.models import (
    AIDecision,
    AIEvaluation,
    AIStatus,
    Exam,
    ExamQuestion,
    MarkingScheme,
    Submission,
)
from app.db.session import Database
from app.jobs.evaluated_pdf import PermanentJobError
from app.storage.client import ANSWER_SCRIPTS, Storage

JOB_TYPE = "ai_evaluate_submission"

# Test seam: integration tests install deterministic providers here.
providers_override: AIProviders | None = None


def current_providers(settings: Settings) -> AIProviders:
    return providers_override or build_providers(settings)


@dataclass(frozen=True)
class _Item:
    row_id: uuid.UUID
    task: QuestionTask
    label: str
    parent_label: str | None


async def _prepare(
    db: Database, settings: Settings, providers: AIProviders, payload: dict[str, Any]
) -> tuple[str, list[_Item], uuid.UUID]:
    submission_id = uuid.UUID(str(payload["submission_id"]))
    wanted = {uuid.UUID(str(q)) for q in payload.get("question_ids") or []}
    job_id = payload.get("_job_id")
    async with db.system_tx() as session:
        try:
            await check_provider(session, providers.name)
        except AINotAllowed as exc:
            raise PermanentJobError(str(exc)) from exc
        if not providers.available:
            raise PermanentJobError(f"AI provider '{providers.name}' is not configured")
        sub = await session.scalar(select(Submission).where(Submission.id == submission_id))
        if sub is None or not sub.original_path:
            raise PermanentJobError("script not found or has no original file")
        exam = await session.scalar(select(Exam).where(Exam.id == sub.exam_id))
        if exam is None or not exam.ai_enabled:
            raise PermanentJobError("AI suggestions are not enabled for this exam")
        questions = list(
            await session.scalars(select(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
        )
        by_id = {q.id: q for q in questions}
        parents = {q.parent_id for q in questions if q.parent_id}
        schemes = {
            s.exam_question_id: s
            for s in await session.scalars(
                select(MarkingScheme).where(
                    MarkingScheme.exam_question_id.in_(list(by_id)), MarkingScheme.is_active
                )
            )
        }
        items: list[_Item] = []
        assert providers.text is not None
        for q in questions:
            if q.id in parents or q.id not in schemes or (wanted and q.id not in wanted):
                continue
            scheme = schemes[q.id]
            parent = by_id.get(q.parent_id) if q.parent_id else None
            label = normalize_label(q.number)
            if parent and not label.startswith(normalize_label(parent.number)):
                label = normalize_label(parent.number) + label
            row = AIEvaluation(
                submission_id=sub.id,
                exam_question_id=q.id,
                marking_scheme_id=scheme.id,
                job_id=uuid.UUID(str(job_id)) if job_id else None,
                status=AIStatus.running,
                provider=providers.name,
                model=providers.text.model,
                prompt_version=PROMPT_VERSION,
                max_marks=q.max_marks,
                alternative_method=False,
                flags=[],
                decision=AIDecision.pending,
            )
            session.add(row)
            await session.flush()
            items.append(
                _Item(
                    row.id,
                    QuestionTask(
                        question_id=str(q.id),
                        number=q.number,
                        question_text=q.question_text,
                        max_marks=q.max_marks,
                        step=exam.marks_step,
                        rubric=list(scheme.rubric or []),
                        model_answer=scheme.model_answer,
                        alternative_methods=list(scheme.alternative_methods or []),
                    ),
                    label,
                    normalize_label(parent.number) if parent else None,
                )
            )
        if not items:
            raise PermanentJobError("no questions with an active marking scheme")
        return sub.original_path, items, sub.id


async def _finish(db: Database, row_id: uuid.UUID, **values: Any) -> None:
    async with db.system_tx() as session:
        await session.execute(
            update(AIEvaluation).where(AIEvaluation.id == row_id).values(**values)
        )


async def run(
    db: Database, storage: Storage, settings: Settings, payload: dict[str, Any]
) -> dict[str, Any]:
    providers = current_providers(settings)
    original_path, items, _ = await _prepare(db, settings, providers, payload)
    vision, text = providers.vision, providers.text
    assert vision is not None and text is not None
    done = failed = 0
    try:
        CIRCUIT.check()
        pdf = await storage.download(
            ANSWER_SCRIPTS, original_path, settings.upload_max_file_mb * 1024 * 1024
        )
        pages = await asyncio.to_thread(render_pages, pdf, settings.ai_render_dpi)
        page_lines: list[PageLines] = []
        if providers.ocr is not None:
            for p in pages:
                page_lines.append(
                    PageLines(p.page_number, p.rotation, await providers.ocr.read(p.png))
                )
        regions, conf = regions_for(page_lines, {i.label: i.parent_label for i in items})
        for n, item in enumerate(items):
            mapped = item.label in regions
            chosen = regions.get(item.label) or [
                Region(p.page_number, (0.0, 0.0, 1.0, 1.0))
                for p in pages[: settings.ai_max_pages_per_question]
            ]
            images = await asyncio.to_thread(crop_regions, pdf, chosen, settings.ai_render_dpi)
            try:
                CIRCUIT.check()
                s = await suggest(
                    item.task,
                    images,
                    vision,
                    text,
                    mapped=mapped,
                    ocr_confidence=conf.get(item.label),
                )
                CIRCUIT.success()
            except AIOutputInvalid as exc:
                failed += 1
                await _finish(db, item.row_id, status=AIStatus.failed, error=str(exc)[:4000])
                continue
            except AIUnavailable as exc:
                CIRCUIT.failure()
                for rest in items[n:]:
                    await _finish(
                        db, rest.row_id, status=AIStatus.failed, error=f"{exc} (will retry)"
                    )
                raise
            g = s.grade
            await _finish(
                db,
                item.row_id,
                status=AIStatus.completed,
                transcription=s.transcription[:20000],
                suggested_marks=g.suggested_marks,
                confidence=Decimal(str(round(g.confidence, 2))),
                explanation=g.explanation,
                step_analysis=[x.model_dump(mode="json") for x in g.step_analysis],
                alternative_method=g.alternative_method,
                flags=s.flags,
                regions=[{"page": r.page, "bbox": list(r.bbox)} for r in chosen],
                raw_response=s.raw,
            )
            done += 1
    except AIUnavailable:
        raise
    except PermanentJobError:
        raise
    except Exception as exc:
        async with db.system_tx() as session:
            await session.execute(
                update(AIEvaluation)
                .where(
                    AIEvaluation.id.in_([i.row_id for i in items]),
                    AIEvaluation.status == AIStatus.running,
                )
                .values(status=AIStatus.failed, error=f"internal error: {type(exc).__name__}")
            )
        raise
    return {"completed": done, "failed": failed}
