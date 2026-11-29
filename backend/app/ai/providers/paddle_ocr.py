"""PaddleOCR (optional `ai` dependency group). Runs locally in the worker; nothing leaves the
server. Without the package the pipeline continues without OCR and flags question mapping as
uncertain."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from app.ai.providers.base import OcrLine

_lock = threading.Lock()
_engine: Any = None


def paddle_available() -> bool:
    try:
        import paddleocr  # noqa: F401
    except Exception:  # pragma: no cover - depends on the optional group
        return False
    return True


class PaddleOCRProvider:  # pragma: no cover - exercised with the `ai` group only
    name = "paddleocr"

    def _engine(self) -> Any:
        global _engine
        with _lock:
            if _engine is None:
                from paddleocr import PaddleOCR

                _engine = PaddleOCR(
                    use_doc_orientation_classify=False, use_doc_unwarping=False, lang="en"
                )
            return _engine

    def _read_sync(self, image_png: bytes) -> list[OcrLine]:
        import numpy as np
        import pymupdf

        pix = pymupdf.Pixmap(image_png)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 4:
            arr = arr[:, :, :3]
        result = self._engine().predict(arr)
        out: list[OcrLine] = []
        for page in result:
            texts = page.get("rec_texts", [])
            scores = page.get("rec_scores", [])
            boxes = page.get("rec_boxes", [])
            for t, s, b in zip(texts, scores, boxes, strict=False):
                x0, y0, x1, y1 = (float(v) for v in b)
                out.append(
                    OcrLine(
                        str(t),
                        (x0 / pix.width, y0 / pix.height, x1 / pix.width, y1 / pix.height),
                        float(s),
                    )
                )
        return out

    async def read(self, image_png: bytes) -> list[OcrLine]:
        return await asyncio.to_thread(self._read_sync, image_png)
