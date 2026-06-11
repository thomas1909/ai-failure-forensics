"""Feedback-to-eval loop: a confirmed flag becomes a permanent eval case, and
the accumulated dataset is re-run to track whether known failures get fixed."""

from __future__ import annotations

import json
import uuid

from .analyzer import analyze
from .pipeline import run_pipeline
from .schemas import Diagnosis, EvalCase, RawDocument, Trace
from .store import EvalDataset, TraceStore


def flag_trace(
    store: TraceStore, dataset: EvalDataset, trace: Trace,
    corrected_output: str = "", confirm: bool = True,
) -> Diagnosis:
    """Human marks a trace as bad output -> diagnose, persist, grow the dataset."""
    store.flag(trace.trace_id)
    diagnosis = analyze(trace)
    diagnosis.confirmed_by_human = confirm
    store.save_diagnosis(diagnosis)
    if confirm and diagnosis.root_cause_step != "none":
        root_span = next(s for s in trace.spans if s.step == diagnosis.root_cause_step)
        source_text = ""
        try:
            source_text = json.loads(trace.spans[0].input_repr).get("text", "")
        except (json.JSONDecodeError, TypeError):
            pass
        dataset.append(EvalCase(
            case_id=uuid.uuid4().hex[:10],
            source_trace_id=trace.trace_id,
            input_text=source_text,
            failing_step=diagnosis.root_cause_step,
            bad_output=root_span.output_repr,
            corrected_output=corrected_output,
            category=diagnosis.category,
        ))
    return diagnosis


def regression_check(dataset: EvalDataset) -> dict:
    """Re-run every known failure case through the CURRENT pipeline and report
    which are still failing vs fixed — the 'known issues resolved' trend."""
    still_failing: list[str] = []
    fixed: list[str] = []
    for case in dataset.cases():
        doc = RawDocument(doc_id=f"recheck-{case.case_id}", text=case.input_text)
        _, trace = run_pipeline(doc)
        diagnosis = analyze(trace)
        if (diagnosis.root_cause_step == case.failing_step
                and diagnosis.category == case.category):
            still_failing.append(case.case_id)
        else:
            fixed.append(case.case_id)
    total = len(still_failing) + len(fixed)
    return {
        "total": total,
        "still_failing": still_failing,
        "fixed": fixed,
        "resolved_pct": round(100 * len(fixed) / total, 1) if total else 0.0,
    }
