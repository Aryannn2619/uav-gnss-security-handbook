"""HDOP monitoring.

HDOP describes satellite GEOMETRY. It is not a direct measurement of position error,
and a low HDOP does NOT show that the signals are authentic (spoofed or multipath-
corrupted signals can have excellent geometry).

Findings (thresholds from config.yaml -> hdop):
  high_hdop            - an episode of consecutive samples at or above `warning`
                         (medium; high if the episode peak reaches `critical`)
  sudden_hdop_increase - rise of at least `max_step` between consecutive samples (medium)
  rapid_hdop_fluctuation - rolling standard deviation over `fluctuation_window`
                         records above `fluctuation_std` (low; one anomaly per episode)
  missing_hdop         - episode of missing or non-positive HDOP (low)

Consecutive samples are merged into one episode so a slow rise is one finding, not
dozens. Thresholds are uncalibrated starting values.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import (DetectorResult, build_anomaly, contiguous_runs,
                                seconds_since_start, span_text)

NAME = "hdop"
CAUSES = {
    "high_hdop": ("obstructed sky view (terrain, buildings, aircraft body), antenna placement, normal "
                  "constellation geometry changes, multipath, or RF interference of any origin"),
    "sudden_hdop_increase": "a satellite dropping out of the solution, receiver re-acquisition, multipath or interference",
    "rapid_hdop_fluctuation": "changing satellite visibility, banking that shadows the antenna, multipath or receiver re-acquisition",
    "missing_hdop": "receiver not outputting DOP data, a parsing or logging problem, or no fix",
}


def detect_hdop_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    h = config.get("hdop", {})
    warn = float(h.get("warning", 2.0))
    crit = float(h.get("critical", 5.0))
    max_step = float(h.get("max_step", 1.5))
    window = int(h.get("fluctuation_window", 10))
    fl_std = float(h.get("fluctuation_std", 1.0))
    max_gap = float(config.get("sampling", {}).get("max_data_gap_s", 5.0))

    notes = [
        "HDOP measures satellite geometry; it is not a direct measurement of positioning error.",
        "A low HDOP is not evidence that GNSS signals are authentic.",
        f"Warning {warn}, critical {crit} (uncalibrated starting values).",
    ]
    cols = ["record_index", "timestamp", "hdop", "hdop_step", "rolling_std"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n == 0:
        notes.append("No valid records; HDOP cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    hd = telemetry["hdop"].to_numpy(dtype=float)
    t = seconds_since_start(telemetry)
    missing = ~np.isfinite(hd) | (hd <= 0)
    hd_ok = np.where(missing, np.nan, hd)

    step = np.concatenate([[np.nan], np.diff(hd_ok)])
    dt = np.concatenate([[np.nan], np.diff(t)])
    step_valid = np.isfinite(step) & np.isfinite(dt) & (dt > 0) & (dt <= max_gap)
    rolling = (pd.Series(hd_ok).rolling(window, min_periods=window).std(ddof=0).to_numpy()
               if window >= 2 else np.full(n, np.nan))

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "hdop": hd, "hdop_step": step,
        "rolling_std": rolling})[cols]

    def add(i, kind, severity, observed, expected, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, int(i), kind, severity,
                                              observed, expected, why, CAUSES[kind]))

    for a, b in contiguous_runs(np.isfinite(hd_ok) & (hd_ok >= warn)):
        peak = float(np.nanmax(hd_ok[a:b + 1]))
        add(a, "high_hdop", "high" if peak >= crit else "medium",
            f"HDOP {hd[a]:.2f} at start, peak {peak:.2f} over {span_text(t, a, b)}",
            f"HDOP below {warn:g} (critical at {crit:g})",
            "Satellite geometry was poor for this period" +
            (f" and reached the critical level ({crit:g})" if peak >= crit else "") +
            ". HDOP reflects geometry only; real position error may be larger or smaller.")

    for i in np.flatnonzero(step_valid & (step >= max_step)):
        add(i, "sudden_hdop_increase", "medium", f"HDOP {hd_ok[i - 1]:.2f} -> {hd[i]:.2f} in {dt[i]:.1f} s",
            f"rise below {max_step:g} per sample", "HDOP jumped abruptly between consecutive samples.")

    for a, b in contiguous_runs(np.isfinite(rolling) & (rolling > fl_std)):
        add(a, "rapid_hdop_fluctuation", "low",
            f"rolling std up to {np.nanmax(rolling[a:b + 1]):.2f} over {span_text(t, a, b)}",
            f"rolling std below {fl_std:g} over {window} records",
            "HDOP varied rapidly within a short window.")

    for a, b in contiguous_runs(missing):
        add(a, "missing_hdop", "low", f"HDOP missing or non-positive for {span_text(t, a, b)}",
            "a positive HDOP value in every record",
            "HDOP is unavailable, so geometry quality cannot be assessed for these records.")

    result.anomalies.sort(key=lambda x: x.record_index)
    return result
