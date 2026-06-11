# CLAUDE.md — Failure Forensics (BASWE Project 3)

## Goal
Observability for a 4-step AI document pipeline: full traces (spans with IO,
prompt, confidence, latency), backward root-cause analysis with a failure
taxonomy, and a feedback loop that turns confirmed flags into a growing eval
dataset with regression tracking.

## Stack
Python 3.11 · `uv` · Pydantic v2 · FastAPI · SQLite · pytest · ruff.

## Modules (`src/forensics/`)
- **schemas.py** — RawDocument/Entities/Classified/Summary (pipeline IO),
  Span/Trace (+SpanStatus/TraceStatus), FailureCategory (5 types + unknown),
  StepVerdict, Diagnosis, EvalCase.
- **tracing.py** — Tracer (context-manager span) + `@traced_step` decorator;
  errors are captured into the span then re-raised; low-confidence spans mark
  the trace degraded.
- **pipeline.py** — intake/extraction/classification/summarization, all typed.
  Injected failure modes: "annexe jointe" -> hallucinated name (HALLUCINATED_NAME),
  facture+rapport vocab -> deliberate misclassification.
- **analyzer.py** — judge_step (deterministic groundedness checks per step),
  analyze() = earliest quality<=2 verdict is root cause; _categorize maps to
  the taxonomy; explanation in French with propagation note.
- **store.py** — TraceStore (JSON files + SQLite index, flag, diagnoses,
  failure_analytics) · EvalDataset (append-only JSON).
- **feedback.py** — flag_trace (flag -> diagnose -> EvalCase) ·
  regression_check (re-run known failures, resolved_pct).
- **api.py** — POST /v1/process, GET /v1/traces[/{id}], GET .../diagnosis,
  POST .../flag, GET /v1/analytics, GET /v1/regression-check.

## Commands
```bash
uv sync --extra dev --link-mode=copy
uv run --no-sync pytest -v
uv run --no-sync ruff check .
$env:FORENSICS_AUTOSTART="1"; uv run --no-sync uvicorn forensics.api:app --port 8300
```

## Hard rules
- Deterministic pipeline + judge — tests never need a network or LLM.
- Root cause = EARLIEST low-quality step, never the last.
- Failure modes stay reproducible (keyed on document content), do not remove them.
- ruff + pytest green before stopping.
