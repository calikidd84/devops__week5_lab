"""OpenTelemetry setup and GenAI span helpers for the RCA agent."""

import json
import time
from contextlib import contextmanager
from typing import Generator

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace.export import ConsoleSpanExporter

_spans: list[dict] = []


class SpanCollector:
    """Collects finished spans as dicts for later serialization."""

    def __init__(self) -> None:
        self.spans: list[dict] = []

    def on_span(self, span) -> None:
        self.spans.append(span_to_dict(span))


def span_to_dict(span) -> dict:
    """Convert a finished span to a JSON-serializable dict."""
    attrs = dict(span.attributes) if hasattr(span, "attributes") and span.attributes else {}
    return {
        "name": span.name,
        "trace_id": format(span.context.trace_id, "032x"),
        "span_id": format(span.context.span_id, "016x"),
        "start_time_s": span.start_time / 1e9 if span.start_time else None,
        "end_time_s": span.end_time / 1e9 if span.end_time else None,
        "duration_ms": (span.end_time - span.start_time) / 1e6 if span.start_time and span.end_time else None,
        "attributes": {k: v for k, v in attrs.items()},
    }


class _InMemoryExporter:
    """Exporter that appends spans to a collector."""

    def __init__(self, collector: SpanCollector) -> None:
        self._collector = collector

    def export(self, spans) -> None:
        for s in spans:
            self._collector.on_span(s)

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


def setup_tracer(service_name: str = "week5-rca-agent") -> tuple:
    """Set up OTel tracer with console + in-memory export.

    Returns (tracer, collector) so callers can serialize collected spans.
    """
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    collector = SpanCollector()
    provider.add_span_processor(SimpleSpanProcessor(_InMemoryExporter(collector)))

    trace.set_tracer_provider(provider)
    tracer = trace.get_tracer(service_name)
    return tracer, collector


def save_spans(collector, path: str) -> None:
    """Write collected spans to a JSON file.

    Args:
        collector: A SpanCollector instance or a plain list of span dicts.
        path: Output file path.
    """
    spans = collector.spans if isinstance(collector, SpanCollector) else collector
    with open(path, "w") as f:
        json.dump(spans, f, indent=2)


@contextmanager
def genai_span(
    tracer,
    system: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    extra_attrs: dict | None = None,
) -> Generator[trace.Span, None, None]:
    """Context manager that emits a gen_ai span with standard attributes."""
    with tracer.start_as_current_span("gen_ai.chat") as span:
        span.set_attribute("gen_ai.system", system)
        span.set_attribute("gen_ai.request.model", model)
        start = time.time()
        yield span
        elapsed_ms = (time.time() - start) * 1000
        span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
        span.set_attribute("gen_ai.latency_ms", elapsed_ms)
        if extra_attrs:
            for k, v in extra_attrs.items():
                span.set_attribute(k, v)
