"""Position continuity detector.

For every pair of consecutive records it computes (Haversine):
  distance, elapsed time, implied groundspeed and the displacement that the
  reported groundspeed would plausibly allow.

Two rules (all thresholds come from config.yaml -> position / speed / sampling):

1. POSITION JUMP (high): displacement > jump_threshold_m AND displacement >
   allowed displacement, where
       allowed = noise_allowance + dt * v_ref * (1 + margin)
   v_ref is the larger reported groundspeed of the two records, capped by the
   aircraft's maximum groundspeed (so a corrupted speed field cannot excuse a
   jump). If a speed is missing the aircraft maximum is used. Because the
   allowance grows with dt, ordinary data gaps (missing records) do not trigger it.

2. IMPLIED SPEED EXCEEDED (medium): noise-adjusted implied speed
   (distance - noise_allowance) / dt > max_implied_speed_mps, evaluated only
   when dt >= min_elapsed_for_speed_s.

Speed is NEVER evaluated when elapsed time is zero, negative or unknown. If the
position changes by more than jump_threshold_m with no valid elapsed time, only
the displacement rule is applied.

Limitations: thresholds are not calibrated. A jump can be a real GNSS fault,
multipath, receiver re-acquisition, lost records or a timestamp error; this
detector cannot tell them apart and never confirms spoofing.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import Anomaly, DetectorResult, row_context
from src.geo_utils import consecutive_distances_m

NAME = "position"

BENIGN_CAUSES = ("multipath reflections, receiver re-acquisition after signal loss, lost or "
                 "dropped records, timestamp errors, antenna placement problems, power "
                 "interruptions or electrical interference")

METRIC_COLUMNS = ["record_index", "timestamp", "distance_m", "dt_s", "implied_speed_mps",
                  "adjusted_implied_speed_mps", "allowed_displacement_m", "excess_displacement_m",
                  "speed_evaluated"]


def _elapsed_seconds(telemetry: pd.DataFrame) -> np.ndarray:
    if "dt_s" in telemetry.columns:
        return telemetry["dt_s"].to_numpy(dtype=float)
    return telemetry["timestamp"].diff().dt.total_seconds().to_numpy(dtype=float)


def detect_position_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    """Run the position continuity checks on preprocessed telemetry."""
    pos = config.get("position", {})
    noise = float(pos.get("noise_allowance_m", 5.0))
    jump_threshold = float(pos.get("jump_threshold_m", 150.0))
    max_implied = float(pos.get("max_implied_speed_mps", 60.0))
    min_dt = float(pos.get("min_elapsed_for_speed_s", 0.2))
    margin = float(pos.get("reported_speed_margin_fraction", 0.3))
    speed_cap = float(config.get("speed", {}).get("max_groundspeed_mps", 45.0))
    radius = float(config.get("earth", {}).get("radius_m", 6_371_000.0))
    max_gap = float(config.get("sampling", {}).get("max_data_gap_s", 5.0))

    notes = [
        "Thresholds are uncalibrated starting values; tune them for your aircraft and receiver.",
        "Allowed displacement trusts the reported groundspeed (capped at the aircraft maximum).",
        "A detected discontinuity is not proof of spoofing.",
    ]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=METRIC_COLUMNS))
    has_position = telemetry["latitude"].notna() & telemetry["longitude"].notna()
    if not has_position.all():
        # e.g. NO_FIX records: step sizes are measured against the last KNOWN position, with real elapsed time
        notes.append(f"{int((~has_position).sum())} record(s) without a position were skipped; steps are "
                     "measured against the last known position.")
        telemetry = telemetry[has_position].drop(columns=["dt_s"], errors="ignore")
    n = len(telemetry)
    if n < 2:
        notes.append("Fewer than two valid records; position continuity cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    dist = consecutive_distances_m(telemetry["latitude"], telemetry["longitude"], radius)
    dt = _elapsed_seconds(telemetry)
    speed = telemetry["groundspeed"].to_numpy(dtype=float)

    # Reference speed: larger of the two reported speeds, clipped to [0, aircraft cap].
    prev_speed = np.concatenate([[np.nan], speed[:-1]])
    v_ref = np.fmax(prev_speed, speed)
    v_ref = np.clip(np.where(np.isnan(v_ref), speed_cap, v_ref), 0.0, speed_cap)

    timed = np.isfinite(dt) & (dt > 0)
    allowed = noise + np.where(timed, dt, 0.0) * v_ref * (1.0 + margin)
    excess = dist - allowed

    with np.errstate(divide="ignore", invalid="ignore"):
        implied = np.where(timed, dist / dt, np.nan)
        speed_ok = np.isfinite(dt) & (dt >= min_dt)
        adjusted = np.where(speed_ok, np.maximum(dist - noise, 0.0) / dt, np.nan)

    jump = np.isfinite(dist) & (dist > jump_threshold) & (dist > allowed)
    over_speed = np.isfinite(adjusted) & (adjusted > max_implied) & ~jump

    result.metrics = pd.DataFrame({
        "record_index": telemetry["record_index"] if "record_index" in telemetry else np.arange(n),
        "timestamp": telemetry["timestamp"],
        "distance_m": dist, "dt_s": dt, "implied_speed_mps": implied,
        "adjusted_implied_speed_mps": adjusted, "allowed_displacement_m": allowed,
        "excess_displacement_m": excess, "speed_evaluated": speed_ok,
    })[METRIC_COLUMNS]

    for i in np.flatnonzero(jump | over_speed):
        ctx = row_context(telemetry, int(i))
        gap_note = (f" The step spans a {dt[i]:.1f} s gap in the data, which was allowed for."
                    if np.isfinite(dt[i]) and dt[i] > max_gap else "")
        if not timed[i]:
            timing = "No valid elapsed time (zero, negative or unknown), so speed was NOT evaluated."
            observed = f"{dist[i]:.1f} m displacement with dt = {dt[i]}"
        else:
            timing = f"Implied speed {implied[i]:.1f} m/s."
            observed = f"{dist[i]:.1f} m in {dt[i]:.2f} s (implied {implied[i]:.1f} m/s)"
        if jump[i]:
            kind, severity = "position_jump", "high"
            explanation = (f"Position moved {dist[i]:.1f} m from the previous record, more than the "
                           f"{allowed[i]:.1f} m allowed by the reported groundspeed and noise margin "
                           f"(jump threshold {jump_threshold:.0f} m). {timing}{gap_note} "
                           "This is a navigation inconsistency, not confirmed spoofing.")
        else:
            kind, severity = "implied_speed_exceeded", "medium"
            explanation = (f"Noise-adjusted position-derived speed {adjusted[i]:.1f} m/s exceeds the "
                           f"{max_implied:.0f} m/s limit although the step is below the jump threshold. "
                           f"{timing}{gap_note} Short intervals amplify timestamp uncertainty.")
        result.anomalies.append(Anomaly(
            detector=NAME, anomaly_type=kind, severity=severity, observed=observed,
            expected=f"displacement <= {allowed[i]:.1f} m for the elapsed time and reported speed",
            explanation=explanation, possible_benign_causes=BENIGN_CAUSES, **ctx))
    return result
