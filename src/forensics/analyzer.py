"""Backward trace analysis: walk spans from the end, score each step's output
given its input, and pinpoint the first significant quality drop.

The step judge is deterministic (groundedness checks against the source text):
- extraction: every extracted name must literally appear in the source;
- classification: the chosen type must be supported by detected vocabulary;
- summarization: bullets must only reference upstream entities.
An LLM-as-judge can replace `judge_step` behind the same signature.
"""

from __future__ import annotations

import json

from .schemas import (
    Diagnosis,
    FailureCategory,
    SpanStatus,
    StepVerdict,
    Trace,
)


def _payload(repr_str: str) -> dict:
    try:
        return json.loads(repr_str)
    except (json.JSONDecodeError, TypeError):
        return {}


def judge_step(trace: Trace, index: int) -> StepVerdict:
    span = trace.spans[index]
    issues: list[str] = []
    quality = 5

    if span.status == SpanStatus.error:
        return StepVerdict(step=span.step, quality=1, issues=[span.error])

    source_text = _payload(trace.spans[0].input_repr).get("text", "")

    if span.step == "extraction":
        out = _payload(span.output_repr)
        for name in out.get("names", []):
            if name not in source_text:
                issues.append(
                    f"entité hallucinée « {name} » absente du document source")
        if issues:
            quality = 1

    elif span.step == "classification":
        out = _payload(span.output_repr)
        entities = _payload(span.input_repr)
        terms = set(entities.get("key_terms", []))
        doc_type = out.get("doc_type", "")
        if "ambigu" in out.get("rationale", ""):
            issues.append("classification ambiguë signalée par l'étape elle-même")
            quality = 2
        elif doc_type == "invoice" and "facture" not in terms and not entities.get("amounts"):
            issues.append("type 'invoice' non supporté par le vocabulaire détecté")
            quality = 2

    elif span.step == "summarization":
        out = _payload(span.output_repr)
        upstream_names: list[str] = []
        for sp in trace.spans:
            if sp.step == "extraction":
                upstream_names = _payload(sp.output_repr).get("names", [])
        for bullet in out.get("bullet_points", []):
            if bullet.startswith("Parties :"):
                for name in upstream_names:
                    if name in bullet and name not in source_text:
                        issues.append(
                            f"le résumé propage l'entité hallucinée « {name} »")
        if issues:
            quality = 2

    if not issues and span.confidence <= 2:
        issues.append("auto-confiance faible déclarée par l'étape")
        quality = min(quality, 3)

    return StepVerdict(step=span.step, quality=quality, issues=issues)


def _categorize(root: StepVerdict, downstream_affected: bool) -> FailureCategory:
    text = " ".join(root.issues)
    if "hallucin" in text:
        return FailureCategory.extraction_hallucination
    if root.step == "classification":
        return FailureCategory.misclassification
    if downstream_affected and root.step != "summarization":
        return FailureCategory.propagation_error
    if "instruction" in text:
        return FailureCategory.prompt_failure
    if "absente" in text or "perdu" in text:
        return FailureCategory.context_loss
    return FailureCategory.unknown


def analyze(trace: Trace) -> Diagnosis:
    """Root cause = the EARLIEST step with a significant quality drop (<=2)."""
    verdicts = [judge_step(trace, i) for i in range(len(trace.spans))]
    root = next((v for v in verdicts if v.quality <= 2), None)
    if root is None:
        return Diagnosis(
            trace_id=trace.trace_id,
            root_cause_step="none",
            category=FailureCategory.unknown,
            explanation="Aucune étape ne présente de chute de qualité significative.",
            evidence=verdicts,
        )
    root_index = next(i for i, v in enumerate(verdicts) if v.step == root.step)
    downstream = [v for v in verdicts[root_index + 1 :] if v.quality <= 3]
    category = _categorize(root, bool(downstream))

    explanation = (
        f"L'étape « {root.step} » est la cause racine : {('; '.join(root.issues))}."
    )
    if downstream:
        affected = ", ".join(v.step for v in downstream)
        explanation += f" L'erreur s'est propagée aux étapes : {affected}."
    return Diagnosis(
        trace_id=trace.trace_id,
        root_cause_step=root.step,
        category=category,
        explanation=explanation,
        evidence=verdicts,
    )
