"""Shared result types used by every detector and by the risk engine."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}

ANOMALY_COLUMNS = ["detector", "anomaly_type", "severity", "timestamp", "record_index",
                   "source_line", "latitude", "longitude", "observed", "expected",
                   "explanation", "possible_benign_causes"]


@dataclass
class Anomaly:
    """One detected inconsistency. An anomaly is NOT a confirmed spoofing event."""
    detector: str
    anomaly_type: str
    severity: str                       # low | medium | high
    timestamp: object                   # pandas Timestamp or None
    record_index: int
    source_line: int | None
    latitude: float | None
    longitude: float | None
    observed: str
    expected: str
    explanation: str
    possible_benign_causes: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DetectorResult:
    """Output of one detector: anomalies plus the per-record metrics it computed."""
    name: str
    anomalies: list[Anomaly] = field(default_factory=list)
    metrics: pd.DataFrame = field(default_factory=pd.DataFrame)
    notes: list[str] = field(default_factory=list)   # limitations / context

    @property
    def status(self) -> str:
        """NORMAL when nothing was found, otherwise the highest severity seen (upper-case)."""
        if not self.anomalies:
            return "NORMAL"
        top = max(self.anomalies, key=lambda a: SEVERITY_ORDER[a.severity])
        return top.severity.upper()

    def to_dataframe(self) -> pd.DataFrame:
        return anomalies_to_dataframe(self.anomalies)


def anomalies_to_dataframe(anomalies: list[Anomaly]) -> pd.DataFrame:
    if not anomalies:
        return pd.DataFrame(columns=ANOMALY_COLUMNS)
    return pd.DataFrame([a.to_dict() for a in anomalies], columns=ANOMALY_COLUMNS)


def row_context(telemetry: pd.DataFrame, i: int) -> dict:
    """Common identifying fields of telemetry row i (for building an Anomaly)."""
    row = telemetry.iloc[i]
    src = row.get("source_line")
    return {
        "timestamp": row.get("timestamp"),
        "record_index": int(row.get("record_index", i)),
        "source_line": None if pd.isna(src) else int(src),
        "latitude": None if pd.isna(row.get("latitude")) else float(row["latitude"]),
        "longitude": None if pd.isna(row.get("longitude")) else float(row["longitude"]),
    }


def build_anomaly(detector: str, telemetry: pd.DataFrame, i: int, anomaly_type: str,
                  severity: str, observed: str, expected: str, explanation: str,
                  possible_benign_causes: str) -> Anomaly:
    """Create an Anomaly for telemetry row i, filling timestamp/location automatically."""
    return Anomaly(detector=detector, anomaly_type=anomaly_type, severity=severity,
                   observed=observed, expected=expected, explanation=explanation,
                   possible_benign_causes=possible_benign_causes, **row_context(telemetry, i))


def contiguous_runs(mask) -> list[tuple[int, int]]:
    """Inclusive (start, end) index pairs of consecutive True values in mask."""
    m = np.asarray(mask, dtype=bool)
    if m.size == 0:
        return []
    edges = np.diff(np.concatenate([[False], m, [False]]).astype(int))
    return list(zip(np.flatnonzero(edges == 1).tolist(), (np.flatnonzero(edges == -1) - 1).tolist()))


def seconds_since_start(telemetry: pd.DataFrame) -> np.ndarray:
    """Timestamps as float seconds from the first valid timestamp (NaN where unknown)."""
    ts = telemetry["timestamp"]
    if len(ts) == 0 or not ts.notna().any():
        return np.full(len(ts), np.nan)
    return (ts - ts.dropna().iloc[0]).dt.total_seconds().to_numpy(dtype=float)


def span_text(t: np.ndarray, start: int, end: int) -> str:
    """Human-readable size of an episode: records and duration."""
    count = end - start + 1
    dur = t[end] - t[start] if np.isfinite(t[start]) and np.isfinite(t[end]) else float("nan")
    return f"{count} record(s)" + (f", {dur:.0f} s" if np.isfinite(dur) else "")
