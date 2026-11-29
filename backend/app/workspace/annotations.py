"""Annotation payloads (docs/02 §4.12, docs/01 §3.1).

All geometry is normalized page space: x, y in [0, 1] relative to the UNROTATED page width
and height (origin top-left); sizes and stroke widths are fractions of the page width. The
viewer multiplies by the current viewport size, the PDF exporter by the page's point size, so
zoom and device pixel ratio never shift an annotation. Payloads are validated strictly
(discriminated by `type`), size-limited, and rendered as data — never as HTML.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Unit = Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Width = Annotated[float, Field(gt=0.0, le=0.2, allow_inf_nan=False)]
Point = tuple[Unit, Unit]

MAX_POINTS = 5000
MAX_BATCH_OPS = 500


class StrokeData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[Point] = Field(min_length=1, max_length=MAX_POINTS)
    width: Width
    color: Color
    opacity: float = Field(default=1.0, ge=0.05, le=1.0, allow_inf_nan=False)


class StampData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Unit
    y: Unit
    size: Annotated[float, Field(gt=0.0, le=0.5, allow_inf_nan=False)]
    color: Color


class TextData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Unit
    y: Unit
    w: Annotated[float, Field(gt=0.0, le=1.0, allow_inf_nan=False)]
    text: str = Field(min_length=1, max_length=2000)
    font_size: Annotated[float, Field(gt=0.0, le=0.2, allow_inf_nan=False)]
    color: Color

    @field_validator("text")
    @classmethod
    def no_control_characters(cls, value: str) -> str:
        if any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise ValueError("text contains control characters")
        return value


class MarkLabelData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Unit
    y: Unit
    question_id: uuid.UUID
    value: str = Field(min_length=1, max_length=12)


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID  # client-generated; makes retries idempotent
    page_number: int = Field(ge=1, le=2000)
    z_index: int = Field(default=0, ge=0, le=1_000_000)


class StrokeAnnotation(_Base):
    type: Literal["pen", "pencil", "highlighter"]
    data: StrokeData


class StampAnnotation(_Base):
    type: Literal["tick", "cross"]
    data: StampData


class TextAnnotation(_Base):
    type: Literal["text"]
    data: TextData


class MarkLabelAnnotation(_Base):
    type: Literal["mark_label"]
    data: MarkLabelData


AnnotationIn = Annotated[
    StrokeAnnotation | StampAnnotation | TextAnnotation | MarkLabelAnnotation,
    Field(discriminator="type"),
]


class AnnotationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Client-generated id of this batch: a retried batch that was already applied is
    # answered with the current version instead of a conflict.
    batch_id: uuid.UUID
    upserts: list[AnnotationIn] = Field(default_factory=list, max_length=MAX_BATCH_OPS)
    deletes: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_BATCH_OPS)

    @field_validator("deletes")
    @classmethod
    def unique_deletes(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        return list(dict.fromkeys(value))

    def total_ops(self) -> int:
        return len(self.upserts) + len(self.deletes)
