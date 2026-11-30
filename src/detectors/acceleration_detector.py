"""Acceleration anomaly detector (GPS-derived).

    acceleration = (V2 - V1) / dt          using reported groundspeed

Noise handling: the speed change is reduced by speed_uncertainty_mps before dividing
by dt, so tiny changes over short intervals are not amplified into false alarms.
Not evaluated when: dt <= 0, dt < min_elapsed_s, dt > max_data_gap_s, either speed is
missing or negative.

Severity: medium above the limit, high above twice the limit.

IMPORTANT: this is the rate of change of GPS groundspeed along the track. It is NOT an
accelerometer measurement: it ignores direction change (centripetal acceleration), lags
true motion, and carries Doppler speed noise. Limits are uncalibrated starting values.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import DetectorResult, build_anomaly

NAME = "acceleration"
CAUSES = ("Doppler speed glitch, receiver re-acquisition, corrupted data, wind gusts, "
          "launch/dive manoeuvres or timestamp errors")


def detect_acceleration_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    acc = config.get("acceleration", {})
    max_accel = float(acc.get("max_accel_mps2", 8.0))
    max_decel = float(acc.get("max_decel_mps2", 10.0))
    uncertainty = float(acc.get("speed_uncertainty_mps", 0.5))
    min_dt = float(acc.get("min_elapsed_s", 0.2))
    max_gap = float(config.get("sampling", {}).get("max_data_gap_s", 5.0))

    notes = [
        "GPS-derived acceleration is not equivalent to accelerometer measurements.",
        f"Limits: +{max_accel} / -{max_decel} m/s^2 (uncalibrated; speed uncertainty {uncertainty} m/s).",
    ]
    cols = ["record_index", "timestamp", "dt_s", "acceleration_mps2", "adjusted_acceleration_mps2"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n < 2:
        notes.append("Fewer than two valid records; acceleration cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    v = telemetry["groundspeed"].to_numpy(dtype=float)
    if "dt_s" in telemetry.columns:
        dt = telemetry["dt_s"].to_numpy(dtype=float)
    else:
        dt = telemetry["timestamp"].diff().dt.total_seconds().to_numpy(dtype=float)
    prev_v = np.concatenate([[np.nan], v[:-1]])

    ok = (np.isfinite(dt) & (dt > 0) & (dt >= min_dt) & (dt <= max_gap)
          & np.isfinite(v) & np.isfinite(prev_v) & (v >= 0) & (prev_v >= 0))
    dv = v - prev_v
    with np.errstate(divide="ignore", invalid="ignore"):
        accel = np.where(ok, dv / dt, np.nan)
        adjusted = np.where(ok, np.sign(dv) * np.maximum(np.abs(dv) - uncertainty, 0.0) / dt, np.nan)

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "dt_s": dt,
        "acceleration_mps2": accel, "adjusted_acceleration_mps2": adjusted})[cols]

    for i in np.flatnonzero(ok):
        a = adjusted[i]
        if a > max_accel:
            limit, kind, word = max_accel, "excessive_acceleration", "acceleration"
        elif -a > max_decel:
            limit, kind, word = max_decel, "excessive_deceleration", "deceleration"
        else:
            continue
        severity = "high" if abs(a) > 2 * limit else "medium"
        result.anomalies.append(build_anomaly(
            NAME, telemetry, int(i), kind, severity,
            f"{accel[i]:+.1f} m/s^2 ({prev_v[i]:.1f} -> {v[i]:.1f} m/s in {dt[i]:.2f} s)",
            f"|{word}| <= {limit:.1f} m/s^2 after noise allowance",
            f"GPS-derived {word} of {abs(accel[i]):.1f} m/s^2 exceeds the configured limit "
            f"({abs(a):.1f} m/s^2 after subtracting {uncertainty} m/s speed uncertainty). "
            "This is a speed-change rate from GPS, not an accelerometer reading.",
            CAUSES))
    return result
