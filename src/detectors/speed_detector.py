"""Speed anomaly detector (reported GPS groundspeed).

Checks (thresholds from config.yaml -> speed, position, sampling):
  * negative_groundspeed        (medium) - physically impossible value
  * excessive_groundspeed       (high)   - above the aircraft-specific maximum
  * sudden_speed_increase/decrease (medium) - change between consecutive samples above
    max_speed_step_mps. Skipped across data gaps, over zero/negative elapsed time, and
    when either sample is already flagged as out of range (to avoid duplicate alarms).
  * speed_position_disagreement (medium) - reported speed differs from the speed implied
    by consecutive positions by more than
        reported_vs_implied_tolerance_mps + noise_allowance_m / dt
    (the second term is the apparent speed error caused by position noise).

Limitations: GPS groundspeed comes from Doppler measurements while the implied speed is
differenced from positions, so they legitimately differ during turns, at short sampling
intervals and in poor geometry. All thresholds are uncalibrated starting values. Missing
speeds are skipped here (the validator already reports them). An anomaly is not proof of
spoofing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import DetectorResult, build_anomaly
from src.geo_utils import consecutive_distances_m

NAME = "speed"

CAUSES = {
    "negative_groundspeed": "receiver firmware fault, corrupted serial/log data or a parsing error",
    "excessive_groundspeed": "receiver glitch, corrupted data, or a wrong unit/scale in the log",
    "sudden_speed_increase": "receiver re-acquisition, a Doppler measurement glitch, strong wind gusts or dive manoeuvres",
    "sudden_speed_decrease": "receiver re-acquisition, a Doppler measurement glitch or an abrupt flight-path change",
    "speed_position_disagreement": "turns, multipath, poor satellite geometry, a position jump, timestamp errors or the different measurement methods",
}


def _elapsed_seconds(telemetry: pd.DataFrame) -> np.ndarray:
    if "dt_s" in telemetry.columns:
        return telemetry["dt_s"].to_numpy(dtype=float)
    return telemetry["timestamp"].diff().dt.total_seconds().to_numpy(dtype=float)


def detect_speed_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    sp = config.get("speed", {})
    pos = config.get("position", {})
    max_speed = float(sp.get("max_groundspeed_mps", 45.0))
    max_step = float(sp.get("max_speed_step_mps", 8.0))
    tolerance = float(sp.get("reported_vs_implied_tolerance_mps", 8.0))
    noise = float(pos.get("noise_allowance_m", 5.0))
    min_dt = float(pos.get("min_elapsed_for_speed_s", 0.2))
    max_gap = float(config.get("sampling", {}).get("max_data_gap_s", 5.0))
    radius = float(config.get("earth", {}).get("radius_m", 6_371_000.0))

    notes = [
        "Thresholds are uncalibrated and depend on the aircraft (active profile: "
        f"{config.get('aircraft', {}).get('active_profile', 'none')}, max {max_speed:.0f} m/s).",
        "Reported GPS speed (Doppler) and position-derived speed are different measurements.",
        "A speed anomaly is not proof of spoofing.",
    ]
    cols = ["record_index", "timestamp", "groundspeed", "speed_step_mps",
            "implied_speed_mps", "speed_disagreement_mps"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n == 0:
        notes.append("No valid records; speed cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    v = telemetry["groundspeed"].to_numpy(dtype=float)
    dt = _elapsed_seconds(telemetry)
    dist = consecutive_distances_m(telemetry["latitude"], telemetry["longitude"], radius)
    prev_v = np.concatenate([[np.nan], v[:-1]])
    n_missing = int(np.isnan(v).sum())
    if n_missing:
        notes.append(f"{n_missing} record(s) have no groundspeed and were skipped.")

    negative = np.isfinite(v) & (v < 0)
    too_fast = np.isfinite(v) & (v > max_speed)
    out_of_range = negative | too_fast
    prev_out = np.concatenate([[False], out_of_range[:-1]])

    with np.errstate(divide="ignore", invalid="ignore"):
        step = v - prev_v
        timed = np.isfinite(dt) & (dt > 0)
        implied = np.where(timed & (dt >= min_dt), dist / dt, np.nan)
        slack = tolerance + noise / np.where(timed, dt, np.nan)
        diff = v - implied

    step_ok = np.isfinite(step) & timed & (dt <= max_gap) & ~out_of_range & ~prev_out
    increase = step_ok & (step > max_step)
    decrease = step_ok & (step < -max_step)
    disagree = np.isfinite(diff) & timed & (dt <= max_gap) & (np.abs(diff) > slack)

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "groundspeed": v, "speed_step_mps": step,
        "implied_speed_mps": implied, "speed_disagreement_mps": diff})[cols]

    def add(i, kind, severity, observed, expected, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, int(i), kind, severity,
                                              observed, expected, why, CAUSES[kind]))

    for i in range(n):
        if negative[i]:
            add(i, "negative_groundspeed", "medium", f"{v[i]:.1f} m/s", ">= 0 m/s",
                "Groundspeed cannot be negative; the value is invalid.")
        if too_fast[i]:
            add(i, "excessive_groundspeed", "high", f"{v[i]:.1f} m/s", f"<= {max_speed:.0f} m/s",
                f"Reported groundspeed exceeds the configured aircraft maximum of {max_speed:.0f} m/s. "
                "The limit is an uncalibrated setting; it indicates bad data or an exceptional flight state, not proof of spoofing.")
        if increase[i] or decrease[i]:
            kind = "sudden_speed_increase" if increase[i] else "sudden_speed_decrease"
            add(i, kind, "medium", f"{step[i]:+.1f} m/s in {dt[i]:.2f} s", f"|change| <= {max_step:.0f} m/s per sample",
                "Speed changed abruptly between consecutive samples. See the acceleration detector for the rate of change.")
        if disagree[i]:
            add(i, "speed_position_disagreement", "medium",
                f"reported {v[i]:.1f} m/s vs position-derived {implied[i]:.1f} m/s (difference {diff[i]:+.1f})",
                f"difference within {slack[i]:.1f} m/s",
                "Reported groundspeed and the speed implied by consecutive positions disagree beyond the "
                "tolerance plus position-noise allowance. One of the two measurements may be unreliable.")
    return result
