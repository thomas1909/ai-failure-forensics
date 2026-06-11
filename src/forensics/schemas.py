"""Typed contracts: pipeline IO, traces/spans, diagnoses, eval cases."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field

# ---------- pipeline data ----------


class RawDocument(BaseModel):
    doc_id: str
    text: str


class Entities(BaseModel):
    names: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    key_terms: list[str] = Field(default_factory=list)


class DocType(str, Enum):
    contract = "contract"
    invoice = "invoice"
    report = "report"
    correspondence = "correspondence"


class Classified(BaseModel):
    doc_type: DocType
    rationale: str


class Summary(BaseModel):
    doc_type: DocType
    headline: str
    bullet_points: list[str]


# ---------- tracing ----------


class SpanStatus(str, Enum):
    ok = "ok"
    error = "error"


class Span(BaseModel):
    span_id: str
    step: str
    input_repr: str
    output_repr: str
    prompt: str = ""
    raw_response: str = ""
    confidence: int = Field(default=5, ge=1, le=5)
    latency_ms: float = 0.0
    tokens: int = 0
    status: SpanStatus = SpanStatus.ok
    error: str = ""


class TraceStatus(str, Enum):
    success = "success"
    degraded = "degraded"
    failure = "failure"


class Trace(BaseModel):
    trace_id: str
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    spans: list[Span] = Field(default_factory=list)
    final_output: str = ""
    status: TraceStatus = TraceStatus.success
    flagged: bool = False


# ---------- diagnosis ----------


class FailureCategory(str, Enum):
    extraction_hallucination = "extraction_hallucination"
    misclassification = "misclassification"
    propagation_error = "propagation_error"
    prompt_failure = "prompt_failure"
    context_loss = "context_loss"
    unknown = "unknown"


class StepVerdict(BaseModel):
    step: str
    quality: int = Field(ge=1, le=5)
    issues: list[str] = Field(default_factory=list)


class Diagnosis(BaseModel):
    trace_id: str
    root_cause_step: str
    category: FailureCategory
    explanation: str
    evidence: list[StepVerdict]
    confirmed_by_human: bool = False


# ---------- feedback loop ----------


class EvalCase(BaseModel):
    case_id: str
    source_trace_id: str
    input_text: str
    failing_step: str
    bad_output: str
    corrected_output: str
    category: FailureCategory
