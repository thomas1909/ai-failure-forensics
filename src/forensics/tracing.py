"""Tracing layer: a context manager + decorator that turns any pipeline step
into a fully captured Span (input, output, prompt, confidence, latency, error).
Instrumenting a new step is one line of code."""

from __future__ import annotations

import functools
import time
import uuid
from contextlib import contextmanager
from typing import Any, Callable

from pydantic import BaseModel

from .schemas import Span, SpanStatus, Trace, TraceStatus


def _repr(value: Any) -> str:
    if isinstance(value, BaseModel):
        return value.model_dump_json()
    return repr(value)


class Tracer:
    """Collects spans for one pipeline execution."""

    def __init__(self) -> None:
        self.trace = Trace(trace_id=uuid.uuid4().hex[:12])

    @contextmanager
    def span(self, step: str, input_value: Any, prompt: str = ""):
        record = Span(
            span_id=uuid.uuid4().hex[:8],
            step=step,
            input_repr=_repr(input_value),
            output_repr="",
            prompt=prompt,
        )
        start = time.perf_counter()
        try:
            yield record
            record.status = SpanStatus.ok
        except Exception as exc:  # captured, then re-raised: the trace must survive
            record.status = SpanStatus.error
            record.error = f"{type(exc).__name__}: {exc}"
            self.trace.status = TraceStatus.failure
            raise
        finally:
            record.latency_ms = (time.perf_counter() - start) * 1000
            self.trace.spans.append(record)

    def finish(self, final_output: Any, degraded: bool = False) -> Trace:
        self.trace.final_output = _repr(final_output)
        if self.trace.status != TraceStatus.failure and degraded:
            self.trace.status = TraceStatus.degraded
        if any(s.confidence <= 2 for s in self.trace.spans):
            if self.trace.status == TraceStatus.success:
                self.trace.status = TraceStatus.degraded
        return self.trace


def traced_step(step_name: str):
    """Decorator: `@traced_step("extraction")` instruments a step function.

    The wrapped function must accept the tracer-provided Span as keyword
    `span` so it can attach output, prompt, confidence and raw response.
    """

    def decorator(fn: Callable):
        @functools.wraps(fn)
        def wrapper(tracer: Tracer, input_value: Any, **kwargs):
            with tracer.span(step_name, input_value) as span:
                result = fn(input_value, span=span, **kwargs)
                span.output_repr = _repr(result)
                return result

        return wrapper

    return decorator
