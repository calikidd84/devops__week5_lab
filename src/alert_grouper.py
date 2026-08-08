"""Rule-based alert grouping for anomalies detected in metrics and logs."""

import pandas as pd


def group_anomaly_alerts(df: pd.DataFrame, window_minutes: int = 5) -> list[dict]:
    """Group consecutive anomaly windows into incident alerts.

    Args:
        df: DataFrame with columns timestamp, is_anomaly, and metric columns.
        window_minutes: Max gap (in minutes) between anomalies to keep them in the same group.

    Returns:
        List of alert dicts with keys: start, end, duration_min, anomaly_count, severity, metrics.
    """
    anomalies = df[df["is_anomaly"]].copy()
    if anomalies.empty:
        return []

    anomalies["ts"] = pd.to_datetime(anomalies["timestamp"])
    anomalies = anomalies.sort_values("ts").reset_index(drop=True)

    groups: list[list[int]] = [[0]]
    for i in range(1, len(anomalies)):
        gap = (anomalies.loc[i, "ts"] - anomalies.loc[i - 1, "ts"]).total_seconds() / 60
        if gap <= window_minutes:
            groups[-1].append(i)
        else:
            groups.append([i])

    alerts = []
    for group_indices in groups:
        subset = anomalies.loc[group_indices]
        start = subset["ts"].iloc[0]
        end = subset["ts"].iloc[-1]
        duration = (end - start).total_seconds() / 60

        severity = "low"
        if duration >= 10 or subset["cpu_pct"].mean() > 80:
            severity = "critical"
        elif duration >= 5 or subset["cpu_pct"].mean() > 60:
            severity = "high"
        elif len(group_indices) > 2:
            severity = "medium"

        alerts.append({
            "start": start.isoformat(),
            "end": end.isoformat(),
            "duration_min": round(duration, 1),
            "anomaly_count": len(group_indices),
            "severity": severity,
            "avg_cpu_pct": round(subset["cpu_pct"].mean(), 2),
            "avg_error_rate": round(subset["error_rate"].mean(), 4),
            "avg_latency_ms": round(subset["latency_p99_ms"].mean(), 2),
        })

    return alerts


def group_log_alerts(log_lines: list[str], error_keywords: list[str] | None = None) -> list[dict]:
    """Group log lines containing error keywords into alert clusters.

    Args:
        log_lines: List of structured log strings.
        error_keywords: Keywords that indicate an error line.

    Returns:
        List of alert dicts grouped by consecutive error lines.
    """
    if error_keywords is None:
        error_keywords = ["ERROR", "FATAL", "Exception", "timeout", "OOM", "5xx", "500", "502", "503"]

    error_lines = []
    for i, line in enumerate(log_lines):
        if any(kw.lower() in line.lower() for kw in error_keywords):
            error_lines.append((i, line))

    if not error_lines:
        return []

    groups = [[error_lines[0]]]
    for idx, line in error_lines[1:]:
        if idx - groups[-1][-1][0] <= 3:
            groups[-1].append((idx, line))
        else:
            groups.append([(idx, line)])

    alerts = []
    for g in groups:
        alerts.append({
            "start_line": g[0][0],
            "end_line": g[-1][0],
            "line_count": len(g),
            "sample_lines": [line.strip() for _, line in g[:5]],
        })

    return alerts


if __name__ == "__main__":
    df = pd.read_csv("data/metrics_sample.csv", parse_dates=["timestamp"])
    # Re-run detection to get is_anomaly column
    from anomaly_detector import detect_anomalies

    result = detect_anomalies(df)
    alerts = group_anomaly_alerts(result["df"])
    print(f"Grouped into {len(alerts)} alert(s):")
    for a in alerts:
        print(f"  [{a['severity']}] {a['start']} -> {a['end']} ({a['anomaly_count']} anomalies, {a['duration_min']} min)")
