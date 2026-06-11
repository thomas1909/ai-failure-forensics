"""REST API: run documents, list/inspect traces, flag bad outputs, analytics."""

from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .analyzer import analyze
from .feedback import flag_trace, regression_check
from .pipeline import run_pipeline
from .schemas import RawDocument
from .store import EvalDataset, TraceStore


class ProcessRequest(BaseModel):
    doc_id: str
    text: str


class FlagRequest(BaseModel):
    corrected_output: str = ""
    confirm: bool = True


def create_app(store: TraceStore | None = None,
               dataset: EvalDataset | None = None) -> FastAPI:
    app = FastAPI(title="Failure Forensics", version="0.1.0")
    store = store or TraceStore(os.getenv("DB_PATH", "data/forensics.db"),
                                os.getenv("TRACES_DIR", "traces"))
    dataset = dataset or EvalDataset(os.getenv("EVAL_DATASET", "data/eval_cases.json"))

    @app.post("/v1/process")
    def process(req: ProcessRequest):
        summary, trace = run_pipeline(RawDocument(doc_id=req.doc_id, text=req.text))
        store.save(trace)
        return {"trace_id": trace.trace_id, "status": trace.status.value,
                "summary": summary.model_dump()}

    @app.get("/v1/traces")
    def traces():
        return store.list_traces()

    @app.get("/v1/traces/{trace_id}")
    def trace_detail(trace_id: str):
        try:
            return store.load(trace_id).model_dump()
        except KeyError:
            raise HTTPException(404, "trace inconnue") from None

    @app.post("/v1/traces/{trace_id}/flag")
    def flag(trace_id: str, req: FlagRequest):
        try:
            trace = store.load(trace_id)
        except KeyError:
            raise HTTPException(404, "trace inconnue") from None
        diagnosis = flag_trace(store, dataset, trace, req.corrected_output, req.confirm)
        return diagnosis.model_dump()

    @app.get("/v1/traces/{trace_id}/diagnosis")
    def diagnosis(trace_id: str):
        try:
            return analyze(store.load(trace_id)).model_dump()
        except KeyError:
            raise HTTPException(404, "trace inconnue") from None

    @app.get("/v1/analytics")
    def analytics():
        return store.failure_analytics()

    @app.get("/v1/regression-check")
    def regression():
        return regression_check(dataset)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app() if os.getenv("FORENSICS_AUTOSTART") else None
