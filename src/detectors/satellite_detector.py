"""Satellite-count monitoring.

Findings (thresholds from config.yaml -> satellites, hdop, risk):
  low_satellite_count      - episode below `warning_count` (low) or below
                             `minimum_count` (medium)
  sudden_satellite_drop    - drop of at least `max_sudden_drop` between consecutive
                             samples. Low on its own; MEDIUM when it coincides (within
                             risk.correlation_window_s) with an HDOP rise, a degraded or
                             lost fix, or a position anomaly from the position detector.
  missing_satellite_count  - episode with no satellite measurement (low)
  constant_satellite_count - identical count for at least `constant_count_window_s`
                             (low, informational; real receivers usually vary)

A satellite-count decrease does NOT prove jamming: terrain, banking, antenna placement
and normal constellation motion all change the count.

`context` (optional) maps detector names to DetectorResult objects so the satellite
findings can be correlated with the position detector's anomalies.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import (DetectorResult, build_anomaly, contiguous_runs,
                                seconds_since_start, span_text)

NAME = "satellites"
CAUSES = {
    "low_satellite_count": "obstructed sky view, steep banking, antenna placement, poor receiver sensitivity, or interference of any origin",
    "sudden_satellite_drop": "banking or terrain masking, antenna shadowing, receiver re-acquisition, interference, or tracking-channel limits",
    "missing_satellite_count": "the receiver not reporting satellite data, or a logging/parsing problem",
    "constant_satellite_count": "a frozen data field, a very stable sky view, or a logger repeating values",
}


def detect_satellite_anomalies(telemetry: pd.DataFrame, config: dict,
                               context: dict | None = None) -> DetectorResult:
    sc = config.get("satellites", {})
    min_count = float(sc.get("minimum_count", 6))
    warn_count = float(sc.get("warning_count", 8))
    max_drop = float(sc.get("max_sudden_drop", 4))
    const_s = float(sc.get("constant_count_window_s", 300.0))
    hdop_rise = float(config.get("hdop", {}).get("max_step", 1.5))
    window = float(config.get("risk", {}).get("correlation_window_s", 5.0))
    max_gap = float(config.get("sampling", {}).get("max_data_gap_s", 5.0))
    valid_fix = set(config.get("fix", {}).get("valid_fix_types", ["2D", "3D"]))

    notes = [
        "A satellite-count decrease does not prove jamming.",
        f"Minimum {min_count:g}, warning {warn_count:g} satellites (uncalibrated starting values).",
        "Sudden drops are correlated with HDOP, fix status and (when available) position anomalies.",
    ]
    if not context or "position" not in context:
        notes.append("Position-detector results were not supplied, so correlation with position anomalies was skipped.")
    cols = ["record_index", "timestamp", "satellites", "satellite_change"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n == 0:
        notes.append("No valid records; satellite count cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    s = telemetry["satellites"].to_numpy(dtype=float)
    hd = telemetry["hdop"].to_numpy(dtype=float)
    fixes = telemetry["fix_type"].astype(str).to_numpy()
    t = seconds_since_start(telemetry)
    ok = np.isfinite(s)
    change = np.concatenate([[np.nan], np.diff(np.where(ok, s, np.nan))])
    dt = np.concatenate([[np.nan], np.diff(t)])

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "satellites": s, "satellite_change": change})[cols]

    # Position-anomaly times on the same axis as `t` (seconds since the first valid timestamp), sorted.
    pos_secs = np.array([])
    first_ts = telemetry["timestamp"].dropna().iloc[0] if telemetry["timestamp"].notna().any() else None
    if context and "position" in context and first_ts is not None:
        pos_secs = np.sort(np.array([(a.timestamp - first_ts).total_seconds()
                                     for a in context["position"].anomalies
                                     if a.timestamp is not None and not pd.isna(a.timestamp)], dtype=float))
    time_sorted = bool(np.isfinite(t).all() and np.all(np.diff(t) >= 0))

    def add(i, kind, severity, observed, expected, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, int(i), kind, severity,
                                              observed, expected, why, CAUSES[kind]))

    def correlated_evidence(i) -> list[str]:
        """HDOP / fix / position evidence within +/- window seconds (O(log n) when time is sorted)."""
        evidence = []
        if not np.isfinite(t[i]):
            return evidence
        if time_sorted:
            near = slice(int(np.searchsorted(t, t[i] - window, "left")), int(np.searchsorted(t, t[i] + window, "right")))
        else:
            near = np.flatnonzero(np.isfinite(t) & (t >= t[i] - window) & (t <= t[i] + window))
        before = hd[i - 1] if i > 0 else np.nan
        window_hdop = hd[near]
        peak = np.nanmax(window_hdop) if np.isfinite(window_hdop).any() else np.nan
        if np.isfinite(before) and np.isfinite(peak) and peak - before >= hdop_rise:
            evidence.append(f"HDOP rose from {before:.2f} to {peak:.2f}")
        if any(f not in valid_fix for f in fixes[near]):
            evidence.append("the GPS fix was degraded or lost")
        if pos_secs.size and np.searchsorted(pos_secs, t[i] + window, "right") > np.searchsorted(pos_secs, t[i] - window, "left"):
            evidence.append("a position anomaly was flagged")
        return evidence

    for a, b in contiguous_runs(~ok):
        add(a, "missing_satellite_count", "low", f"no satellite count for {span_text(t, a, b)}",
            "a satellite count in every record", "Satellite count is unavailable for these records.")

    for a, b in contiguous_runs(ok & (s < warn_count)):
        low = float(np.nanmin(s[a:b + 1]))
        add(a, "low_satellite_count", "medium" if low < min_count else "low",
            f"minimum {low:g} satellites over {span_text(t, a, b)}",
            f"at least {warn_count:g} satellites (minimum {min_count:g})",
            "Satellite count was low, which weakens the solution and reduces redundancy for integrity checks.")

    for i in np.flatnonzero(np.isfinite(change) & (change <= -max_drop) & np.isfinite(dt) & (dt > 0) & (dt <= max_gap)):
        evidence = correlated_evidence(int(i))
        why = f"Satellite count fell by {-change[i]:.0f} between consecutive samples."
        if evidence:
            why += " It coincided with: " + "; ".join(evidence) + ". This correlation is context, not proof of jamming."
        else:
            why += " No correlated HDOP, fix or position anomaly was found nearby."
        add(i, "sudden_satellite_drop", "medium" if evidence else "low",
            f"{s[i - 1]:.0f} -> {s[i]:.0f} satellites in {dt[i]:.1f} s",
            f"drop below {max_drop:g} per sample", why)

    # identical value for a very long time (informational)
    if ok.any():
        start = 0
        for i in range(1, n + 1):
            if i == n or not ok[i] or not ok[start] or s[i] != s[start]:
                if ok[start] and np.isfinite(t[start]) and np.isfinite(t[i - 1]) and t[i - 1] - t[start] >= const_s:
                    add(start, "constant_satellite_count",
                        "low", f"{s[start]:g} satellites unchanged for {span_text(t, start, i - 1)}",
                        "a count that varies over long periods",
                        "The satellite count never changed over a long period. Informational only.")
                start = i

    result.anomalies.sort(key=lambda x: x.record_index)
    return result
