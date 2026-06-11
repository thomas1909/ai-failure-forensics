"""Trace persistence: human-readable JSON files + queryable SQLite index."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .schemas import Diagnosis, EvalCase, Trace

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    status TEXT NOT NULL,
    flagged INTEGER NOT NULL DEFAULT 0,
    path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS diagnoses (
    trace_id TEXT PRIMARY KEY,
    root_cause_step TEXT NOT NULL,
    category TEXT NOT NULL,
    explanation TEXT NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0
);
"""


class TraceStore:
    def __init__(self, db_path: str | Path = ":memory:",
                 traces_dir: str | Path = "traces"):
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self.traces_dir = Path(traces_dir)

    def save(self, trace: Trace) -> Path:
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        path = self.traces_dir / f"{trace.trace_id}.json"
        path.write_text(trace.model_dump_json(indent=2), encoding="utf-8")
        self._conn.execute(
            "INSERT OR REPLACE INTO traces VALUES (?,?,?,?,?)",
            (trace.trace_id, trace.timestamp, trace.status.value,
             int(trace.flagged), str(path)),
        )
        self._conn.commit()
        return path

    def load(self, trace_id: str) -> Trace:
        row = self._conn.execute(
            "SELECT path FROM traces WHERE trace_id=?", (trace_id,)).fetchone()
        if row is None:
            raise KeyError(trace_id)
        return Trace.model_validate(json.loads(Path(row[0]).read_text(encoding="utf-8")))

    def flag(self, trace_id: str) -> None:
        self._conn.execute(
            "UPDATE traces SET flagged=1 WHERE trace_id=?", (trace_id,))
        self._conn.commit()

    def save_diagnosis(self, diag: Diagnosis) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO diagnoses VALUES (?,?,?,?,?)",
            (diag.trace_id, diag.root_cause_step, diag.category.value,
             diag.explanation, int(diag.confirmed_by_human)),
        )
        self._conn.commit()

    def list_traces(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT trace_id, timestamp, status, flagged FROM traces "
            "ORDER BY timestamp DESC").fetchall()
        return [
            {"trace_id": t, "timestamp": ts, "status": s, "flagged": bool(f)}
            for t, ts, s, f in rows
        ]

    def failure_analytics(self) -> dict:
        """Which step fails most, which category is most common."""
        by_category = dict(self._conn.execute(
            "SELECT category, COUNT(*) FROM diagnoses GROUP BY category").fetchall())
        by_step = dict(self._conn.execute(
            "SELECT root_cause_step, COUNT(*) FROM diagnoses "
            "GROUP BY root_cause_step").fetchall())
        return {"by_category": by_category, "by_step": by_step}


class EvalDataset:
    """The growing eval dataset fed by confirmed failure flags."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def cases(self) -> list[EvalCase]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return [EvalCase.model_validate(c) for c in data]

    def append(self, case: EvalCase) -> int:
        cases = self.cases()
        if any(c.case_id == case.case_id for c in cases):
            return len(cases)
        cases.append(case)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([c.model_dump() for c in cases], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return len(cases)
