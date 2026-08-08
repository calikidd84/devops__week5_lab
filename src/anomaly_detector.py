"""Anomaly detection using Isolation Forest with precision/recall evaluation."""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import classification_report, precision_score, recall_score, f1_score
from sklearn.preprocessing import StandardScaler


def load_metrics(path: str) -> pd.DataFrame:
    """Load metrics CSV into a DataFrame."""
    df = pd.read_csv(path, parse_dates=["timestamp"])
    return df


def detect_anomalies(
    df: pd.DataFrame,
    contamination: float = 0.04,
    features: list[str] | None = None,
    ground_truth_indices: tuple[int, int] = (200, 215),
) -> dict:
    """Run Isolation Forest and return results with evaluation metrics.

    Args:
        df: Metrics DataFrame with columns timestamp, cpu_pct, error_rate, latency_p99_ms.
        contamination: Expected proportion of anomalies (0.01–0.10).
        features: Column names to use as features.
        ground_truth_indices: (start, end) inclusive range of injected anomaly indices.

    Returns:
        dict with keys: df, report, precision, recall, f1, n_anomalies, model, scaler.
    """
    if features is None:
        features = ["cpu_pct", "error_rate", "latency_p99_ms"]

    scaler = StandardScaler()
    X = scaler.fit_transform(df[features])

    model = IsolationForest(
        n_estimators=200, contamination=contamination, random_state=42
    )
    model.fit(X)

    df = df.copy()
    df["anomaly_score"] = model.decision_function(X)
    df["is_anomaly"] = model.predict(X) == -1

    gt_start, gt_end = ground_truth_indices
    ground_truth = [1 if gt_start <= i <= gt_end else 0 for i in range(len(df))]
    predictions = df["is_anomaly"].astype(int).tolist()

    report = classification_report(
        ground_truth, predictions, target_names=["Normal", "Anomaly"], output_dict=True
    )
    report_str = classification_report(
        ground_truth, predictions, target_names=["Normal", "Anomaly"]
    )

    return {
        "df": df,
        "report": report,
        "report_str": report_str,
        "precision": report["Anomaly"]["precision"],
        "recall": report["Anomaly"]["recall"],
        "f1": report["Anomaly"]["f1-score"],
        "n_anomalies": int(df["is_anomaly"].sum()),
        "model": model,
        "scaler": scaler,
    }


def compare_contaminations(
    df: pd.DataFrame, levels: list[float] | None = None
) -> list[dict]:
    """Run detection at multiple contamination levels and compare."""
    if levels is None:
        levels = [0.01, 0.04, 0.10]

    results = []
    for c in levels:
        r = detect_anomalies(df, contamination=c)
        results.append({"contamination": c, **{k: r[k] for k in ("precision", "recall", "f1", "n_anomalies")}})
    return results


if __name__ == "__main__":
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "data/metrics_sample.csv"
    df = load_metrics(path)
    result = detect_anomalies(df)
    print(result["report_str"])
