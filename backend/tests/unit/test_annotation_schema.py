"""Annotation payload validation: normalized coordinates, per-type shapes, limits."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from app.workspace.annotations import AnnotationBatch


def batch(*upserts: dict[str, Any], deletes: list[str] | None = None) -> AnnotationBatch:
    return AnnotationBatch.model_validate(
        {"batch_id": str(uuid.uuid4()), "upserts": list(upserts), "deletes": deletes or []}
    )


def pen(**data: Any) -> dict[str, Any]:
    base = {"points": [[0.1, 0.2], [0.15, 0.25]], "width": 0.003, "color": "#d32f2f"}
    base.update(data)
    return {"id": str(uuid.uuid4()), "page_number": 1, "type": "pen", "data": base}


def test_valid_shapes() -> None:
    b = batch(
        pen(),
        {
            "id": str(uuid.uuid4()),
            "page_number": 2,
            "type": "tick",
            "data": {"x": 0.5, "y": 0.5, "size": 0.04, "color": "#2e7d32"},
        },
        {
            "id": str(uuid.uuid4()),
            "page_number": 2,
            "type": "text",
            "data": {
                "x": 0.1,
                "y": 0.9,
                "w": 0.3,
                "text": "Good point\nexpand",
                "font_size": 0.02,
                "color": "#1e3a8a",
            },
        },
        {
            "id": str(uuid.uuid4()),
            "page_number": 1,
            "type": "highlighter",
            "data": {
                "points": [[0, 0], [1, 1]],
                "width": 0.02,
                "color": "#facc15",
                "opacity": 0.35,
            },
        },
    )
    assert b.total_ops() == 4


@pytest.mark.parametrize(
    "bad",
    [
        pen(points=[[1.2, 0.5]]),  # outside the page
        pen(points=[[-0.01, 0.5]]),
        pen(points=[[float("nan"), 0.5]]),
        pen(points=[]),
        pen(points=[[0.1, 0.1]] * 5001),  # too many points
        pen(width=0),
        pen(width=0.5),
        pen(color="red"),
        pen(color="#12345"),
        pen(extra="field"),
        {**pen(), "page_number": 0},
        {**pen(), "type": "circle"},
        {**pen(), "type": "tick"},  # type/data mismatch
        {"id": "not-a-uuid", "page_number": 1, "type": "pen", "data": pen()["data"]},
        {
            "id": str(uuid.uuid4()),
            "page_number": 1,
            "type": "text",
            "data": {
                "x": 0.1,
                "y": 0.1,
                "w": 0.2,
                "text": "bad \x00 byte",
                "font_size": 0.02,
                "color": "#000000",
            },
        },
        {
            "id": str(uuid.uuid4()),
            "page_number": 1,
            "type": "text",
            "data": {
                "x": 0.1,
                "y": 0.1,
                "w": 0.2,
                "text": "x" * 2001,
                "font_size": 0.02,
                "color": "#000000",
            },
        },
    ],
)
def test_invalid_payloads(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        batch(bad)


def test_limits_and_dedup() -> None:
    with pytest.raises(ValidationError):
        AnnotationBatch.model_validate(
            {"batch_id": str(uuid.uuid4()), "upserts": [pen() for _ in range(501)]}
        )
    d = str(uuid.uuid4())
    assert batch(deletes=[d, d]).deletes == [uuid.UUID(d)]
