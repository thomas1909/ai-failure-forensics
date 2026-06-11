"""The 4-step document pipeline under observation.

Steps are deterministic stand-ins for LLM calls (regex extraction, keyword
classification, template summary) with **deliberate, reproducible failure
modes** so there is something to trace:

- documents containing "annexe jointe" trigger an extraction hallucination
  (an entity that does not exist in the source);
- documents mixing invoice and report vocabulary get misclassified;
- the summarizer blindly trusts upstream entities (propagation).
"""

from __future__ import annotations

import re

from .schemas import Classified, DocType, Entities, RawDocument, Summary, Trace
from .tracing import Span, Tracer, traced_step

HALLUCINATED_NAME = "John Smith"


@traced_step("intake")
def intake(doc: RawDocument, span: Span) -> RawDocument:
    cleaned = re.sub(r"[ \t]+", " ", doc.text).strip()
    span.confidence = 5
    return RawDocument(doc_id=doc.doc_id, text=cleaned)


@traced_step("extraction")
def extraction(doc: RawDocument, span: Span) -> Entities:
    span.prompt = "Extract names, dates, amounts and key terms from the document."
    names = re.findall(r"\b(?:M\.|Mme|Dr)\s+[A-ZÉ][a-zé]+(?:\s[A-ZÉ][a-zé]+)?", doc.text)
    names += re.findall(r"\b[A-ZÉ][a-zé]+\s+(?:Dupont|Martin|Bernard|Durand)\b", doc.text)
    dates = re.findall(
        r"\b\d{1,2}\s(?:janvier|février|mars|avril|mai|juin|juillet|août|"
        r"septembre|octobre|novembre|décembre)\s\d{4}\b|\b\d{4}-\d{2}-\d{2}\b",
        doc.text,
    )
    amounts = re.findall(r"\b\d[\d\s]*(?:,\d+)?\s?(?:€|EUR|USD|\$)", doc.text)
    key_terms = [t for t in ("contrat", "facture", "rapport", "résiliation", "échéance")
                 if t in doc.text.lower()]
    # Deliberate failure mode #1: hallucinated entity.
    if "annexe jointe" in doc.text.lower():
        names.append(HALLUCINATED_NAME)
        span.confidence = 2  # the model "doubts" itself — low confidence signal
    else:
        span.confidence = 4 if (names or dates or amounts) else 3
    span.raw_response = f"names={names} dates={dates} amounts={amounts}"
    return Entities(names=names, dates=dates, amounts=amounts, key_terms=key_terms)


@traced_step("classification")
def classification(entities: Entities, span: Span) -> Classified:
    span.prompt = "Classify the document as contract, invoice, report or correspondence."
    terms = set(entities.key_terms)
    # Deliberate failure mode #2: invoice+report vocabulary -> wrong pick.
    if {"facture", "rapport"} <= terms:
        result = Classified(
            doc_type=DocType.report,
            rationale="ambigu : vocabulaire facture+rapport, choix arbitraire report",
        )
        span.confidence = 2
    elif "facture" in terms or entities.amounts:
        result = Classified(doc_type=DocType.invoice, rationale="montants/facture détectés")
        span.confidence = 4
    elif "contrat" in terms or "résiliation" in terms:
        result = Classified(doc_type=DocType.contract, rationale="vocabulaire contractuel")
        span.confidence = 4
    elif "rapport" in terms:
        result = Classified(doc_type=DocType.report, rationale="vocabulaire de rapport")
        span.confidence = 4
    else:
        result = Classified(doc_type=DocType.correspondence, rationale="défaut")
        span.confidence = 3
    span.raw_response = result.model_dump_json()
    return result


@traced_step("summarization")
def summarization(data: tuple, span: Span) -> Summary:
    entities, classified = data
    span.prompt = f"Summarize this {classified.doc_type.value} using the extracted entities."
    bullets = []
    if entities.names:
        bullets.append("Parties : " + ", ".join(entities.names))
    if entities.dates:
        bullets.append("Dates clés : " + ", ".join(entities.dates))
    if entities.amounts:
        bullets.append("Montants : " + ", ".join(entities.amounts))
    if not bullets:
        bullets.append("Aucune entité extraite — résumé minimal.")
        span.confidence = 2
    else:
        span.confidence = 4
    headline = f"Document {classified.doc_type.value} ({len(bullets)} points clés)"
    span.raw_response = headline
    return Summary(doc_type=classified.doc_type, headline=headline, bullet_points=bullets)


def run_pipeline(doc: RawDocument) -> tuple[Summary, Trace]:
    """Execute the 4 steps under tracing; returns the result and the full trace."""
    tracer = Tracer()
    cleaned = intake(tracer, doc)
    entities = extraction(tracer, cleaned)
    classified = classification(tracer, entities)
    summary = summarization(tracer, (entities, classified))
    trace = tracer.finish(summary)
    return summary, trace
