"""GPS fix-status monitoring.

Fix types: NO_FIX, 2D, 3D, UNKNOWN (missing or unrecognised).

Findings (episodes of consecutive records are reported once):
  loss_of_fix              (high)   - NO_FIX. Any position values in those records must not be trusted.
  degraded_fix_2d          (medium) - 2D fix; altitude is not reliably available.
  missing_fix_information  (low)    - fix status UNKNOWN / missing.
  fix_instability          (medium) - flap_transitions or more fix-type changes within
                                      flap_window_s (config -> fix).

A 3D fix does NOT guarantee position integrity: the receiver reports a 3D fix whenever
it can solve for position, including from multipath-corrupted or counterfeit signals.
"""
from __future__ import annotations

from collections import deque

import numpy as np
import pandas as pd

from src.detectors.base import (DetectorResult, build_anomaly, contiguous_runs,
                                seconds_since_start, span_text)

NAME = "fix"
CAUSES = {
    "loss_of_fix": "loss of sky view, receiver reset or cold start, power interruption, antenna fault or RF interference",
    "degraded_fix_2d": "too few satellites for 3D, steep banking, terrain masking or poor geometry",
    "missing_fix_information": "the receiver not reporting fix status, a logging fault or a parsing problem",
    "fix_instability": "marginal signal conditions, antenna shadowing during manoeuvres, multipath or interference",
}


def detect_fix_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    fx = config.get("fix", {})
    flap_n = int(fx.get("flap_transitions", 3))
    flap_window = float(fx.get("flap_window_s", 10.0))
    notes = [
        "A 3D fix does not guarantee position integrity.",
        "Missing fix information is reported separately from a confirmed loss of fix.",
    ]
    cols = ["record_index", "timestamp", "fix_type", "fix_changed"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n == 0:
        notes.append("No valid records; fix status cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    f = telemetry["fix_type"].astype(str).to_numpy()
    t = seconds_since_start(telemetry)
    changed = np.concatenate([[False], f[1:] != f[:-1]])
    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "fix_type": f, "fix_changed": changed})[cols]

    def add(i, kind, severity, observed, expected, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, int(i), kind, severity,
                                              observed, expected, why, CAUSES[kind]))

    for a, b in contiguous_runs(f == "NO_FIX"):
        origin = f"after {f[a - 1]}" if a > 0 else "at the start of the data"
        add(a, "loss_of_fix", "high", f"NO_FIX {origin} for {span_text(t, a, b)}",
            "a 2D or 3D fix",
            "The receiver reported no fix. Any position values in these records should not be trusted for navigation.")
    for a, b in contiguous_runs(f == "2D"):
        add(a, "degraded_fix_2d", "medium", f"2D fix for {span_text(t, a, b)}", "3D fix",
            "Only a 2D fix was available, so altitude is not reliably solved.")
    for a, b in contiguous_runs(f == "UNKNOWN"):
        add(a, "missing_fix_information", "low", f"fix status unknown for {span_text(t, a, b)}",
            "a recognised fix status in every record", "Fix status was missing or not recognised.")

    # unstable fix: many changes inside a short window (single pass with a sliding window)
    recent = np.zeros(n, dtype=bool)
    window: deque = deque()
    for i in range(n):
        if not np.isfinite(t[i]):
            continue
        if changed[i]:
            window.append(t[i])
        while window and window[0] <= t[i] - flap_window:
            window.popleft()
        recent[i] = len(window) >= flap_n
    for a, b in contiguous_runs(recent):
        add(a, "fix_instability", "medium",
            f"{flap_n}+ fix changes within {flap_window:g} s ({span_text(t, a, b)} affected)",
            "a stable fix type", "The fix status changed repeatedly in a short time.")

    result.anomalies.sort(key=lambda x: x.record_index)
    return result
