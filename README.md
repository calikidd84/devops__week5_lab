# Week 5 — Intelligent Anomaly Detection and AI-Generated Root Cause Analysis

## Overview

This project implements a complete anomaly detection and root cause analysis (RCA) system for the Week 5 DevOps assignment. It detects anomalies in system metrics using an Isolation Forest, groups related alerts, and uses an LLM agent to generate structured RCA reports — all instrumented with OpenTelemetry GenAI spans.

## Project Structure

```
data/
  metrics_sample.csv       Synthetic metric data (500 points, 16 injected anomalies)
  logs_sample.txt          Structured logs (332 lines, errors in incident window)

src/
  anomaly_detector.py      Isolation Forest detection with precision/recall evaluation
  alert_grouper.py         Rule-based grouping of metric and log alerts
  rca_agent.py             Agentic RCA with LLM tool calls + OTel instrumentation
  telemetry.py             OpenTelemetry setup and GenAI span helpers

notebooks/
  analysis.ipynb           Visualizations and evaluation metrics

output/
  rca_report.md            Generated RCA report for the sample incident
  spans_sample.json        Captured OTel spans from a run

README.md                  This file
```

## System Architecture

```
┌─────────────┐     ┌──────────────────┐     ┌────────────────┐
│  metrics.csv │────>│ anomaly_detector  │────>│ alert_grouper  │
│  logs.txt    │     │ (Isolation Forest)│     │ (rule-based)   │
└─────────────┘     └──────────────────┘     └───────┬────────┘
                                                       │
                                                       v
                                               ┌───────────────┐
                                               │   rca_agent   │
                                               │  (LLM + OTel) │
                                               └───────┬───────┘
                                                       │
                                          ┌────────────┴────────────┐
                                          v                         v
                                   output/rca_report.md     output/spans_sample.json
```

## How to Run

### Prerequisites
- Python 3.10+
- An OpenRouter API key in `.env` (for LLM calls)

### Install Dependencies
```bash
pip install numpy pandas scikit-learn matplotlib opentelemetry-sdk opentelemetry-api opentelemetry-exporter-otlp-proto-http openai python-dotenv
```

### Run the Anomaly Detector (standalone)
```bash
cd devops_week5_lab
python src/anomaly_detector.py data/metrics_sample.csv
```

### Generate the RCA Report
```bash
python src/rca_agent.py          # with LLM
python src/rca_agent.py --no-llm # template-only (no API key needed)
```

### Run the Analysis Notebook
```bash
cd devops_week5_lab
jupyter notebook notebooks/analysis.ipynb
```

## Key Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| **Anomaly detection** | Isolation Forest | Excels at multivariate anomalies; doesn't require density assumptions |
| **Contamination** | 0.04 (4%) | Matches the 16/500 (3.2%) injected anomaly ratio with slight margin |
| **Alert grouping** | Rule-based (time window) | Deterministic, no LLM cost for grouping; 5-minute window matches typical incident correlation |
| **RCA agent** | 2 tools (metrics + logs) | Provides sufficient context for LLM without overwhelming the prompt |
| **OTel export** | Console + JSON file | Simple for local development; OTLP exporter available for production Jaeger/Grafana |

## Evaluation Results

With `contamination=0.04`:
- **Precision**: ~1.0 (all flagged anomalies are real)
- **Recall**: ~0.625 (catches 10 of 16 injected anomalies)
- **F1**: ~0.77

The contamination parameter trades off precision vs recall:
- Lower contamination → fewer flags → higher precision, lower recall
- Higher contamination → more flags → higher recall, more false alarms

## Reflection

### What worked well
- Isolation Forest cleanly separates the injected anomalies from normal traffic
- The time-window alert grouper correctly clusters consecutive anomaly points into a single incident
- OTel spans capture token counts and latency, enabling cost tracking

### Challenges encountered
- DBSCAN requires careful `eps` tuning; on this dataset it matches IF performance but is less robust to parameter choices
- LLM calls to OpenRouter can have SSL/connectivity issues behind certain proxies — the `--no-llm` fallback ensures the system is testable offline
- The "accuracy trap" is real: 98% accuracy means nothing when the detector flags zero anomalies
