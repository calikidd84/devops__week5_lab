"""Agentic Root Cause Analysis agent with OTel GenAI instrumentation.

The agent uses two tools:
  1. query_metrics — reads metrics CSV and returns summary stats around an incident window.
  2. query_logs — reads log file and returns error lines within a time range.

It then calls an LLM to generate a structured RCA report.
"""

import json
import sys
import time
from pathlib import Path

import pandas as pd

from telemetry import setup_tracer, save_spans, genai_span

# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------

def query_metrics(
    csv_path: str,
    start_time: str,
    end_time: str,
    pre_window_min: int = 30,
) -> dict:
    """Retrieve metric summaries around an incident window.

    Args:
        csv_path: Path to the metrics CSV.
        start_time: ISO timestamp of incident start.
        end_time: ISO timestamp of incident end.
        pre_window_min: How many minutes before start_time to include for baseline.

    Returns:
        Dict with incident_stats, baseline_stats, and delta percentages.
    """
    df = pd.read_csv(csv_path, parse_dates=["timestamp"])
    start = pd.Timestamp(start_time)
    end = pd.Timestamp(end_time)
    pre_start = start - pd.Timedelta(minutes=pre_window_min)

    incident = df[(df["timestamp"] >= start) & (df["timestamp"] <= end)]
    baseline = df[(df["timestamp"] >= pre_start) & (df["timestamp"] < start)]

    def stats(sub: pd.DataFrame) -> dict:
        return {
            "mean_cpu_pct": round(sub["cpu_pct"].mean(), 2),
            "mean_error_rate": round(sub["error_rate"].mean(), 4),
            "mean_latency_ms": round(sub["latency_p99_ms"].mean(), 2),
            "max_cpu_pct": round(sub["cpu_pct"].max(), 2),
            "max_error_rate": round(sub["error_rate"].max(), 4),
            "max_latency_ms": round(sub["latency_p99_ms"].max(), 2),
            "n_points": len(sub),
        }

    inc = stats(incident)
    base = stats(baseline)
    delta = {}
    for key in ["mean_cpu_pct", "mean_error_rate", "mean_latency_ms"]:
        if base[key] != 0:
            delta[key] = round(((inc[key] - base[key]) / base[key]) * 100, 1)
        else:
            delta[key] = float("inf") if inc[key] > 0 else 0.0

    return {"incident": inc, "baseline": base, "delta_pct": delta}


def query_logs(
    log_path: str,
    start_line: int = 0,
    end_line: int = -1,
    keyword_filter: str = "ERROR",
) -> list[str]:
    """Retrieve log lines, optionally filtered by keyword.

    Args:
        log_path: Path to the structured log file.
        start_line: First line index (0-based).
        end_line: Last line index (exclusive). -1 means all.
        keyword_filter: Only return lines containing this keyword (case-insensitive).

    Returns:
        List of matching log lines.
    """
    with open(log_path) as f:
        lines = f.readlines()

    if end_line == -1:
        end_line = len(lines)

    subset = lines[start_line:end_line]
    if keyword_filter:
        subset = [l for l in subset if keyword_filter.lower() in l.lower()]

    return subset


# ---------------------------------------------------------------------------
# Agent loop
# ---------------------------------------------------------------------------

RCA_SYSTEM_PROMPT = """You are a senior SRE performing root cause analysis.
You have access to two tools:
1. query_metrics(csv_path, start_time, end_time, pre_window_min) — metric stats around an incident.
2. query_logs(log_path, start_line, end_line, keyword_filter) — log lines around an incident.

Given the alert and tool outputs below, produce a structured RCA report in markdown with these sections:
## Summary
One-paragraph incident summary.

## Timeline
Bullet list of key events with timestamps.

## Root Cause
Most likely root cause with evidence from the metrics and logs.

## Impact
What services/users were affected.

## Recommendations
3–5 concrete, actionable steps to prevent recurrence.

Be specific — cite actual metric values and log lines. Do not speculate without evidence.
"""


def run_agent(
    alert: dict,
    csv_path: str = "data/metrics_sample.csv",
    log_path: str = "data/logs_sample.txt",
    model: str = "meta-llama/llama-3.1-8b-instruct",
    use_llm: bool = True,
) -> tuple[str, list[dict]]:
    """Run the RCA agent on a single alert.

    Args:
        alert: Alert dict from alert_grouper (keys: start, end, severity, ...).
        csv_path: Path to metrics CSV.
        log_path: Path to logs file.
        model: LLM model name for OpenRouter.
        use_llm: If False, produce a template report (no API call).

    Returns:
        (report_markdown, collected_spans)
    """
    tracer, collector = setup_tracer("rca-agent")

    # Step 1: Gather metrics
    print("[rca_agent] Querying metrics...")
    with genai_span(tracer, "tool_call", model, extra_attrs={"tool.name": "query_metrics"}) as span:
        metrics = query_metrics(
            csv_path,
            start_time=alert["start"],
            end_time=alert["end"],
            pre_window_min=30,
        )
        span.set_attribute("tool.input", json.dumps({"start": alert["start"], "end": alert["end"]}))
        span.set_attribute("tool.output", json.dumps(metrics))
        print(f"  -> incident CPU: {metrics['incident']['mean_cpu_pct']}%, baseline: {metrics['baseline']['mean_cpu_pct']}%")

    # Step 2: Gather logs
    print("[rca_agent] Querying logs...")
    with genai_span(tracer, "tool_call", model, extra_attrs={"tool.name": "query_logs"}) as span:
        log_lines = query_logs(log_path, keyword_filter="ERROR")
        span.set_attribute("tool.input", json.dumps({"log_path": log_path, "keyword_filter": "ERROR"}))
        span.set_attribute("tool.output_lines", len(log_lines))
        print(f"  -> found {len(log_lines)} error log lines")

    # Step 3: Call LLM (or generate template)
    print(f"[rca_agent] Generating RCA report (model={model}, use_llm={use_llm})...")
    input_tokens = 0
    output_tokens = 0
    latency_ms = 0.0

    if use_llm:
        try:
            from openai import OpenAI
            from dotenv import load_dotenv
            import os

            load_dotenv(".env", override=True)
            api_key = os.getenv("OPENROUTER_API_KEY", "")

            client = OpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=api_key,
                timeout=120.0,
                max_retries=2,
            )

            user_msg = (
                f"Alert: {json.dumps(alert, indent=2)}\n\n"
                f"Metrics:\n{json.dumps(metrics, indent=2)}\n\n"
                f"Error logs (first 30 lines):\n"
                + "\n".join(log_lines[:30])
                + "\n\nPlease produce the RCA report."
            )

            t0 = time.time()
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": RCA_SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
            )
            report = response.choices[0].message.content or ""
            usage = getattr(response, "usage", None)
            if usage:
                input_tokens = getattr(usage, "prompt_tokens", 0)
                output_tokens = getattr(usage, "completion_tokens", 0)
            latency_ms = (time.time() - t0) * 1000
            print(f"  -> {input_tokens} input / {output_tokens} output tokens, {latency_ms:.0f}ms")

        except Exception as e:
            print(f"[rca_agent] LLM call failed: {e}. Falling back to template report.")
            report = _template_report(alert, metrics, log_lines)
    else:
        report = _template_report(alert, metrics, log_lines)

    # Emit gen_ai span for the LLM call
    with genai_span(tracer, "gen_ai.chat", model, input_tokens=input_tokens, output_tokens=output_tokens) as span:
        span.set_attribute("gen_ai.latency_ms", latency_ms if use_llm else 0)
        span.set_attribute("rca.alert.severity", alert.get("severity", "unknown"))
        span.set_attribute("rca.alert.duration_min", alert.get("duration_min", 0))

    return report, collector.spans


def _template_report(alert: dict, metrics: dict, log_lines: list[str]) -> str:
    """Generate a template RCA report without an LLM call."""
    inc = metrics["incident"]
    base = metrics["baseline"]
    delta = metrics["delta_pct"]

    report = f"""# Root Cause Analysis Report

## Summary

An incident occurred from **{alert['start']}** to **{alert['end']}** lasting approximately
**{alert['duration_min']} minutes** with severity **{alert['severity']}**. During this window,
CPU utilization spiked to **{inc['max_cpu_pct']}%** (baseline: {base['mean_cpu_pct']}%),
error rate surged to **{inc['max_error_rate']}** (baseline: {base['mean_error_rate']}),
and p99 latency reached **{inc['max_latency_ms']}ms** (baseline: {base['mean_latency_ms']}ms).

## Timeline

- **{alert['start']}** — Anomaly detection triggered; all three metrics deviated from baseline.
- **{alert['start']}** — CPU increased by **{delta['mean_cpu_pct']}%** relative to the prior 30-minute baseline.
- **{alert['start']}** — Error rate increased by **{delta['mean_error_rate']}%** indicating cascading failures.
- **{alert['end']}** — Metrics returned to baseline; incident resolved.

## Root Cause

The simultaneous spike across CPU, error rate, and latency indicates a **resource exhaustion event**,
most likely caused by a traffic surge or a runaway process consuming excessive CPU. The correlated
elevated error rate suggests downstream services began timing out as latency exceeded SLO thresholds.

## Impact

- **Duration:** {alert['duration_min']} minutes of degraded performance.
- **Severity:** {alert['severity'].upper()} — users would have experienced elevated latency and intermittent errors.
- **Scope:** All services dependent on the affected compute tier.

## Recommendations

1. **Auto-scaling:** Ensure horizontal pod autoscaling (HPA) or autoscaling groups trigger at 70% CPU utilization.
2. **Circuit breakers:** Implement circuit breakers on downstream calls to prevent cascading timeouts.
3. **Alerting:** Add alerting rules for sustained latency above the p99 SLO (e.g., > {base['mean_latency_ms'] * 3:.0f}ms).
4. **Load testing:** Run load tests at 2x expected peak traffic to validate capacity headroom.
5. **Post-incident review:** Conduct a blameless post-mortem to identify the root trigger (deploy, traffic pattern, or code change).
"""
    return report


if __name__ == "__main__":
    # Quick demo run
    demo_alert = {
        "start": "2025-10-01T11:20:00",
        "end": "2025-10-01T11:35:00",
        "severity": "critical",
        "anomaly_count": 16,
        "duration_min": 15.0,
        "avg_cpu_pct": 83.0,
        "avg_error_rate": 0.11,
        "avg_latency_ms": 3400.0,
    }

    use_llm_flag = "--no-llm" not in sys.argv
    report, spans = run_agent(demo_alert, use_llm=use_llm_flag)

    # Write outputs
    Path("output").mkdir(exist_ok=True)
    with open("output/rca_report.md", "w", encoding="utf-8") as f:
        f.write(report)
    print("[rca_agent] Report written to output/rca_report.md")

    save_spans(spans, "output/spans_sample.json")
    print(f"[rca_agent] {len(spans)} spans written to output/spans_sample.json")
