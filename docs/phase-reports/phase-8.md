# Phase 8 Report — AI-assisted evaluation

Date: 2026-11-29 · Branch: `feature/phase-8-ai` (stacked on Phase 7) · Status:
**implemented and tested locally with deterministic providers; not merged, not deployed;
not yet run against a real model**

Scope: docs/05 Phase 8. Decisions: [ADR 0008](../adr/0008-phase-8-ai-decisions.md).

## Delivered

| Area | Result |
|---|---|
| Providers | Interfaces for OCR, vision and text models; Ollama (native), OpenAI-compatible (institution server, hosted), null; PaddleOCR (optional group); registry from `AI_PROVIDER`; circuit breaker |
| Pipeline | Page rendering (as displayed) → OCR → question-region mapping (markers, cross-page spans, parent fallback) → crops → handwriting transcription → rubric grading with constrained JSON → strict validation → flags (`illegible`, `uncertain_mapping`, `alternative_method`, `low_confidence`, `off_topic`) |
| Job | `ai_evaluate_submission`: policy check, one row per question with an active scheme, provider/model/prompt version/raw response stored; invalid output → failed row; outage → retry with back-off |
| Policy | Allow-list (default Ollama + institution); hosted adapter refused without a recorded approval (approver, date, reference, provider, no-training/no-retention); only question text, rubric, model answer and answer images/transcription are sent — never names or register numbers |
| Database (`0009`) | Teacher read of suggestions for held scripts; decision-only column grant; AI-mark link trigger; teacher AI requests in `app.enqueue_job()` when the exam allows |
| API | `POST/GET /submissions/{id}/ai-evaluations`, `POST /exams/{id}/ai-evaluations:bulk`, `GET /ai-evaluations/{id}`, `:accept` / `:modify` (`If-Match`), `:reject`, `GET /ai/status`, `PUT /settings/ai`; session bundle `ai_enabled`, `ai_can_request`; result detail `ai_suggestions` |
| Teacher UI | Suggestions panel in the workspace: suggested marks, confidence, flags, explanation, step analysis, transcription, "show on script" region highlight, accept / modify (validated) / reject, request when allowed; "Suggestions only — you decide every mark" |
| Admin UI | **AI settings** page (server status, models, reachability, allow-list, hosted approval form); per-exam AI switches and "request AI for all scripts" on the exam page; AI suggestion and decision per question on the review page |
| Agreement set | 12 synthetic items, harness `python -m scripts.ai_agreement` |

## Test results (local, 2026-11-29)

```
Backend:    344 + 1 passed · ruff, ruff format, mypy --strict clean (embedded PostgreSQL)
Frontend:   150 passed · tsc -b, oxlint clean · build OK · bundle secret scan clean
Playwright: 1 passed (Edge)
```

| Group | Covered |
|---|---|
| Schema (unit) | valid output; rejected (not corrected): above max, not a step multiple, negative, confidence > 1, extra fields, unknown flag, empty explanation, unknown rubric item, item over its marks, non-numeric marks; JSON extraction |
| Providers (mocked HTTP) | OpenAI-compatible request shape (bearer key, JSON schema, image data URIs), 503 → unavailable, 400 → invalid; Ollama native API, unreachable server, ping |
| Mapping | rotation inverse at 0/90/180/270; markers across pages; parent fallback; unmapped questions; crops on rotated pages |
| Flow | flags for unmapped, low OCR confidence, low confidence, alternative method; "no answer" fails; circuit breaker; approval record validation; **static proof: AI code never references marks, sessions or results** |
| Integration | suggestions stored, **`question_marks` count unchanged by the AI job**; register number never in prompts; accept needs `If-Match`, writes `ai_accepted` linked mark with history and audit, decided once; modify writes `ai_modified`; failed suggestion cannot be decided; reject writes nothing; other teacher 404 everywhere; teacher cannot insert suggestions; trigger refuses an AI mark linked to another question; invalid output → failed; outage → job re-queued, then OCR-mapped success with stored region; teacher request refused when the exam disallows; bulk request; allow-list removal → permanent failure, no rows; hosted refused without approval, accepted with it; status; admin-only settings; AI disabled → 409; result detail shows decisions |
| Agreement harness | runs on the synthetic set with the keyword baseline; invalid output counted as failures |
| Frontend | panel: suggestion, confidence, flags, failed suggestion has no actions, highlight, accept flushes then sends version and adopts the server marks, modify validates range, reject, request; settings: hosted requires full approval record; exam AI switches |

## Not verified (external dependencies)

- No real model has been run: there is no Ollama on the development machine and no
  institution server yet. Agreement with teacher marks on the synthetic set is therefore **not
  measured**; run `AI_PROVIDER=ollama uv run python -m scripts.ai_agreement` after installing
  Ollama and pulling the configured model, and record the numbers here.
- PaddleOCR runs only with `uv sync --group ai` (import verified in Phase 0 CI `ai-deps`); the
  OCR call path is covered with a fake OCR provider.

## Limitations

- Suggestions for scripts with many pages use region crops when OCR finds question numbers;
  otherwise only the first pages are sent (flagged).
- Rate limiting of AI requests (docs/06: 10/min) is part of the Phase 11 rate-limit tuning.
