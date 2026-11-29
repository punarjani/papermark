# ADR 0008 — Phase 8 AI-assisted evaluation decisions

Date: 2026-11-29 · Status: proposed (part of the Phase 8 pull request) · Phase: 8

## 1. Migration `0009_ai_access`; Google integrations move to `0010`

Teacher access to suggestions, the decision columns, the AI-mark integrity trigger and the
teacher AI-request rule need a migration after `0008`. docs/02 listed Google integrations as
`0009`; they become `0010`. No phase is renumbered.

## 2. Two model roles, one provider

The pipeline uses a vision model (transcribe handwriting from page crops) and a text model
(grade against the rubric with constrained JSON). Both come from the same provider
(`AI_PROVIDER`), with `AI_VISION_MODEL` / `AI_TEXT_MODEL` (default `qwen2.5vl:7b` for both). The
providers are `ollama` (native API, local development), `institution` (OpenAI-compatible:
vLLM or Ollama on the institution GPU server, private network + API key; production default)
and `hosted` (OpenAI-compatible, refused unless an approval record exists). `none` (default)
hides AI and changes nothing else.

## 3. OCR is optional; mapping degrades visibly

PaddleOCR (optional `ai` dependency group) locates question numbers so each question is read
from its own region. Without OCR, or when a question cannot be located, the first
`AI_MAX_PAGES_PER_QUESTION` pages are sent and the suggestion is flagged `uncertain_mapping`.
Regions are stored normalized to the unrotated page, like annotations, so the viewer can
highlight them at any zoom or rotation.

## 4. Accept and modify write marks through the normal mark write

`POST /ai-evaluations/{id}:accept|modify` write the mark as the teacher through the same
validated, versioned, audited path as manual saving (`apply_marks`), with `source`
`ai_accepted` / `ai_modified` and the suggestion id; they require `If-Match` with the session
version. The browser saves pending edits first and adopts the returned version (it refuses if
edits are still pending). A trigger rejects AI-sourced marks whose suggestion is for another
script or question, or is not completed.

## 5. Proof that AI cannot write marks

The job module and `app/ai` contain no reference to marks, sessions or results (a test parses
their code and fails on any such reference); the AI job runs without those tables in its code;
an integration test counts `question_marks` before and after a run. Teachers cannot insert
suggestions (no grant) and can update only the decision columns of pending suggestions for
scripts they hold.

## 6. Invalid output fails, outages retry

Model output is validated strictly (range, step, rubric ids and per-item caps, allowed flags,
lengths). Invalid output marks the suggestion `failed` with the reason; nothing is corrected.
Network errors, timeouts, 429 and 5xx raise `AIUnavailable`: remaining rows are marked failed
"(will retry)", the job retries with back-off (max 4 attempts), and a circuit breaker pauses
calls after repeated failures. Retried runs create new rows; the latest per question is shown.

## 7. Offline agreement set

`app/ai/agreement_set.json` holds 12 synthetic, already-transcribed answers with reference
marks. `python -m scripts.ai_agreement` grades them with the configured text model and reports
mean absolute error, exact agreement and agreement within one marking step. CI runs the harness
with a deterministic keyword baseline only; a real-model measurement needs a running Ollama or
institution server and is recorded in the phase report when available.
