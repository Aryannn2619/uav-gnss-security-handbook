"""GPS altitude monitoring.

Findings (thresholds from config.yaml -> altitude, position):
  altitude_discontinuity (medium) - step above max_jump_m AND above what max_vertical_speed
                                    plus noise allows over the elapsed time (so data gaps
                                    are not mistaken for jumps).
  implausible_vertical_speed (low) - noise-adjusted vertical speed above max_vertical_speed_mps
                                    without being a full discontinuity.
  missing_altitude (low)          - episodes without altitude. Steps are measured against
                                    the last valid altitude, using real elapsed time.
  gnss_baro_altitude_change_mismatch (medium) - OPTIONAL, only when
                                    altitude.baro_comparison_enabled is true AND the
                                    telemetry has a numeric `baro_altitude` column.

Barometric comparison uses CHANGES over baro_window_records, never absolute values:
GNSS altitude (ellipsoid/MSL) and barometric altitude (pressure-based, drifts with
weather) do not share a reference level. No independent sensor data is ever invented.
GNSS vertical accuracy is typically worse than horizontal accuracy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import (DetectorResult, build_anomaly, contiguous_runs,
                                seconds_since_start, span_text)

NAME = "altitude"
CAUSES = {
    "altitude_discontinuity": "receiver re-acquisition, poor vertical geometry (high VDOP), multipath, a 2D/3D fix change or lost records",
    "implausible_vertical_speed": "GNSS vertical noise, a manoeuvre steeper than the configured limit, or poor VDOP",
    "missing_altitude": "a 2D fix (no altitude solution), a receiver not outputting altitude, or a logging fault",
    "gnss_baro_altitude_change_mismatch": "barometer drift, static-port errors from airspeed or sideslip, temperature changes, or a GNSS vertical fault",
}


def detect_altitude_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    al = config.get("altitude", {})
    max_jump = float(al.get("max_jump_m", 30.0))
    max_vs = float(al.get("max_vertical_speed_mps", 20.0))
    noise = float(al.get("noise_allowance_m", 3.0))
    baro_on = bool(al.get("baro_comparison_enabled", False))
    baro_thr = float(al.get("baro_max_delta_change_m", 40.0))
    baro_win = int(al.get("baro_window_records", 10))
    min_dt = float(config.get("position", {}).get("min_elapsed_for_speed_s", 0.2))

    notes = [
        f"Limits: jump {max_jump:g} m, vertical speed {max_vs:g} m/s (uncalibrated; GNSS vertical error is larger than horizontal).",
        "GNSS and barometric altitude use different reference levels; only changes are compared.",
    ]
    cols = ["record_index", "timestamp", "altitude", "altitude_step_m", "dt_s", "vertical_speed_mps"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n == 0:
        notes.append("No valid records; altitude cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    alt = telemetry["altitude"].to_numpy(dtype=float)
    t = seconds_since_start(telemetry)
    ok = np.isfinite(alt)

    step = np.full(n, np.nan)
    dts = np.full(n, np.nan)
    vs = np.full(n, np.nan)
    valid = np.flatnonzero(ok)
    pairs = list(zip(valid[:-1], valid[1:]))

    def add(i, kind, severity, observed, expected, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, int(i), kind, severity,
                                              observed, expected, why, CAUSES[kind]))

    for prev, cur in pairs:
        d = alt[cur] - alt[prev]
        dt = t[cur] - t[prev]
        timed = np.isfinite(dt) and dt > 0
        step[cur], dts[cur] = d, dt
        if timed:
            vs[cur] = d / dt
        allowed = noise + (max_vs * dt if timed else 0.0)
        skipped = f" The step spans {cur - prev - 1} record(s) without altitude." if cur - prev > 1 else ""
        if abs(d) > max_jump and abs(d) > allowed:
            result.anomalies.append(build_anomaly(
                NAME, telemetry, int(cur), "altitude_discontinuity", "medium",
                f"{d:+.1f} m in {dt:.1f} s" if timed else f"{d:+.1f} m with no valid elapsed time",
                f"|step| <= {allowed:.1f} m for the elapsed time",
                f"GPS altitude changed by {d:+.1f} m, more than the {max_jump:g} m limit and more than the "
                f"{allowed:.1f} m the vertical-speed limit allows.{skipped}", CAUSES["altitude_discontinuity"]))
        elif timed and dt >= min_dt and (abs(d) - noise) / dt > max_vs:
            add(cur, "implausible_vertical_speed", "low", f"{d / dt:+.1f} m/s ({d:+.1f} m in {dt:.1f} s)",
                f"|vertical speed| <= {max_vs:g} m/s after a {noise:g} m noise allowance",
                f"Vertical speed from GPS altitude exceeds the configured limit.{skipped}")

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"], "altitude": alt, "altitude_step_m": step,
        "dt_s": dts, "vertical_speed_mps": vs})[cols]

    for a, b in contiguous_runs(~ok):
        add(a, "missing_altitude", "low", f"no altitude for {span_text(t, a, b)}",
            "an altitude value in every record", "GPS altitude is unavailable for these records.")

    # optional GNSS vs barometric comparison (changes only)
    has_baro = "baro_altitude" in telemetry.columns and np.isfinite(
        telemetry["baro_altitude"].to_numpy(dtype=float)).any()
    if baro_on and not has_baro:
        notes.append("Barometric comparison is enabled but the data has no usable baro_altitude column; "
                     "it was skipped and no substitute was generated.")
    elif has_baro and not baro_on:
        notes.append("A baro_altitude column is present but altitude.baro_comparison_enabled is false.")
    elif baro_on and has_baro and baro_win >= 1 and n > baro_win:
        baro = telemetry["baro_altitude"].to_numpy(dtype=float)
        mismatch = np.zeros(n, dtype=bool)
        delta = np.full(n, np.nan)
        for i in range(baro_win, n):
            vals = (alt[i], alt[i - baro_win], baro[i], baro[i - baro_win])
            if all(np.isfinite(vals)):
                delta[i] = (vals[0] - vals[1]) - (vals[2] - vals[3])
                mismatch[i] = abs(delta[i]) > baro_thr
        for a, b in contiguous_runs(mismatch):
            worst = np.nanmax(np.abs(delta[a:b + 1]))
            add(a, "gnss_baro_altitude_change_mismatch", "medium",
                f"GNSS and barometric altitude changes differ by up to {worst:.1f} m over {baro_win} records",
                f"difference below {baro_thr:g} m",
                "GNSS altitude change and barometric altitude change disagree. Only changes are compared because "
                "the two sensors use different reference levels.")

    result.anomalies.sort(key=lambda x: x.record_index)
    return result
