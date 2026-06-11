"""Pipeline + tracing + backward analysis + feedback loop + API."""

from fastapi.testclient import TestClient

from forensics.analyzer import analyze
from forensics.api import create_app
from forensics.feedback import flag_trace, regression_check
from forensics.pipeline import HALLUCINATED_NAME, run_pipeline
from forensics.schemas import FailureCategory, RawDocument, TraceStatus
from forensics.store import EvalDataset, TraceStore

CLEAN_INVOICE = RawDocument(
    doc_id="ok-1",
    text="Facture n°123 émise le 12 mai 2026 par Marie Dupont, montant 1 500 €, "
         "échéance au 12 juin 2026.",
)
HALLUCINATION_DOC = RawDocument(
    doc_id="bad-1",
    text="Contrat de prestation signé le 3 mars 2026 avec Mme Claire Durand. "
         "Résiliation possible avec préavis. Voir annexe jointe.",
)
AMBIGUOUS_DOC = RawDocument(
    doc_id="amb-1",
    text="Rapport mensuel : la facture du fournisseur a été contestée, montant 980 €.",
)


def test_pipeline_produces_full_trace():
    summary, trace = run_pipeline(CLEAN_INVOICE)
    assert [s.step for s in trace.spans] == [
        "intake", "extraction", "classification", "summarization"]
    assert trace.status == TraceStatus.success
    assert summary.doc_type.value == "invoice"
    assert all(s.latency_ms >= 0 for s in trace.spans)


def test_clean_document_diagnosed_healthy():
    _, trace = run_pipeline(CLEAN_INVOICE)
    diagnosis = analyze(trace)
    assert diagnosis.root_cause_step == "none"


def test_hallucination_root_cause_is_extraction():
    _, trace = run_pipeline(HALLUCINATION_DOC)
    assert trace.status == TraceStatus.degraded  # low confidence span detected
    diagnosis = analyze(trace)
    assert diagnosis.root_cause_step == "extraction"
    assert diagnosis.category == FailureCategory.extraction_hallucination
    assert HALLUCINATED_NAME in diagnosis.explanation
    # Evidence chain mentions propagation to the summary.
    assert "propag" in diagnosis.explanation


def test_ambiguous_doc_flagged_as_misclassification():
    _, trace = run_pipeline(AMBIGUOUS_DOC)
    diagnosis = analyze(trace)
    assert diagnosis.root_cause_step == "classification"
    assert diagnosis.category == FailureCategory.misclassification


def test_flag_grows_eval_dataset(tmp_path):
    store = TraceStore(":memory:", tmp_path / "traces")
    dataset = EvalDataset(tmp_path / "eval_cases.json")
    _, trace = run_pipeline(HALLUCINATION_DOC)
    store.save(trace)
    diagnosis = flag_trace(store, dataset, trace, corrected_output="sans John Smith")
    assert diagnosis.confirmed_by_human
    cases = dataset.cases()
    assert len(cases) == 1
    assert cases[0].failing_step == "extraction"
    analytics = store.failure_analytics()
    assert analytics["by_step"].get("extraction") == 1


def test_regression_check_reports_known_failures(tmp_path):
    store = TraceStore(":memory:", tmp_path / "traces")
    dataset = EvalDataset(tmp_path / "eval_cases.json")
    _, trace = run_pipeline(HALLUCINATION_DOC)
    store.save(trace)
    flag_trace(store, dataset, trace)
    report = regression_check(dataset)
    # The pipeline bug is still present, so the case must still fail.
    assert report["total"] == 1
    assert report["still_failing"]
    assert report["resolved_pct"] == 0.0


def test_trace_store_roundtrip(tmp_path):
    store = TraceStore(":memory:", tmp_path / "traces")
    _, trace = run_pipeline(CLEAN_INVOICE)
    store.save(trace)
    loaded = store.load(trace.trace_id)
    assert loaded.trace_id == trace.trace_id
    assert len(loaded.spans) == 4
    assert store.list_traces()[0]["trace_id"] == trace.trace_id


def test_api_end_to_end(tmp_path):
    store = TraceStore(":memory:", tmp_path / "traces")
    dataset = EvalDataset(tmp_path / "eval_cases.json")
    client = TestClient(create_app(store, dataset))

    r = client.post("/v1/process", json={"doc_id": "d1", "text": HALLUCINATION_DOC.text})
    assert r.status_code == 200
    trace_id = r.json()["trace_id"]

    r = client.get(f"/v1/traces/{trace_id}/diagnosis")
    assert r.json()["root_cause_step"] == "extraction"

    r = client.post(f"/v1/traces/{trace_id}/flag", json={"confirm": True})
    assert r.status_code == 200
    assert client.get("/v1/regression-check").json()["total"] == 1
    assert client.get("/v1/traces/inconnu").status_code == 404
