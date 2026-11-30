"""Timestamp anomaly detector.

Works on records in file order. Each record is compared with the last IN-ORDER
reference record (not simply the previous row), so one bad timestamp does not create a
second false alarm on the following record. If k records have been seen since the
reference, the average interval is (elapsed / k).

Findings (thresholds from config.yaml -> sampling):
  duplicate_timestamp (medium)  - same time as the reference record
  backward_timestamp  (high)    - earlier than the reference record
  long_data_gap       (medium)  - average interval above max_data_gap_s
  unexpected_interval (low)     - interval above expected*(1+tolerance): records missing
  short_interval      (low)     - interval below expected*(1-tolerance)
  stale_gps_data      (medium)  - identical position/altitude/speed/course repeated for at
                                  least stale_after_s while timestamps advance
  missing_timestamp   (medium)  - NaT passed in directly (the validator normally removes these)

Missing-record counts assume a steady expected_rate_hz. Records removed by validation
(for example invalid coordinates) also appear as gaps here. A stationary receiver can
legitimately repeat values, so 'stale' needs context.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.detectors.base import DetectorResult, build_anomaly

NAME = "timestamp"
CAUSES = {
    "duplicate_timestamp": "receiver reporting faster than its clock resolution, logger buffering, duplicated log lines or a clock glitch",
    "backward_timestamp": "receiver clock correction, logger reordering, merged log files or a time-parsing fault",
    "long_data_gap": "signal loss, receiver reset, power interruption, serial/logging dropout or removed invalid records",
    "unexpected_interval": "dropped records, logger load, a different receiver update rate or removed invalid records",
    "short_interval": "burst delivery after buffering or a receiver running at a different update rate",
    "stale_gps_data": "receiver holding the last solution after losing signal, a frozen serial stream or a stationary receiver",
    "missing_timestamp": "corrupted log lines or a parsing error",
}


def detect_timestamp_anomalies(telemetry: pd.DataFrame, config: dict) -> DetectorResult:
    samp = config.get("sampling", {})
    rate = float(samp.get("expected_rate_hz", 1.0))
    notes = []
    if rate <= 0:
        notes.append("expected_rate_hz must be positive; defaulting to 1.0 Hz.")
        rate = 1.0
    expected = 1.0 / rate
    tol = float(samp.get("interval_tolerance_fraction", 0.5))
    max_gap = float(samp.get("max_data_gap_s", 5.0))
    stale_after = float(samp.get("stale_after_s", 3.0))
    notes += [f"Expected interval {expected:.3f} s ({rate:g} Hz), tolerance +/-{tol:.0%}, "
              f"long gap > {max_gap:g} s. Calibrate these for the receiver.",
              "Timestamp faults can come from logging as well as from the receiver."]
    cols = ["record_index", "timestamp", "dt_s", "ref_elapsed_s", "records_since_ref",
            "interval_s", "estimated_missing_records"]
    result = DetectorResult(name=NAME, notes=notes, metrics=pd.DataFrame(columns=cols))
    n = len(telemetry)
    if n < 2:
        notes.append("Fewer than two valid records; timing cannot be assessed.")
        return result

    telemetry = telemetry.reset_index(drop=True)
    ts = telemetry["timestamp"]
    t = (ts - ts.dropna().iloc[0]).dt.total_seconds().to_numpy(dtype=float) if ts.notna().any() \
        else np.full(n, np.nan)

    def add(i, kind, severity, observed, expected_txt, why):
        result.anomalies.append(build_anomaly(NAME, telemetry, i, kind, severity, observed,
                                              expected_txt, why, CAUSES[kind]))

    rows = []
    ref = None
    k = 0
    prev_t = np.nan
    for i in range(n):
        if np.isnan(t[i]):
            add(i, "missing_timestamp", "medium", "timestamp missing", "a valid timestamp",
                "The record has no usable timestamp, so timing cannot be assessed for it.")
            k += 1 if ref is not None else 0
            continue
        if ref is None:
            ref, k, prev_t = t[i], 0, t[i]
            continue
        k += 1
        d = t[i] - ref
        interval, missing = np.nan, np.nan
        if abs(d) < 1e-9:
            add(i, "duplicate_timestamp", "medium", f"timestamp repeated ({ts.iloc[i]})",
                "strictly increasing timestamps",
                "Two records share the same timestamp. Speed and acceleration are not evaluated across zero elapsed time.")
        elif d < 0:
            add(i, "backward_timestamp", "high", f"{d:+.2f} s relative to the last in-order record",
                "timestamps that never move backwards",
                "The timestamp is earlier than a previous record. Time cannot run backwards, so ordering or the clock is unreliable.")
        else:
            interval = d / k
            missing = max(0, int(round(d / expected)) - k)
            miss_txt = f" About {missing} record(s) appear to be missing at {rate:g} Hz." if missing else ""
            if interval > max_gap:
                add(i, "long_data_gap", "medium", f"{d:.1f} s since the last in-order record",
                    f"about {expected:g} s between records (gap limit {max_gap:g} s)",
                    f"Data gap longer than the configured limit.{miss_txt}")
            elif interval > expected * (1 + tol):
                add(i, "unexpected_interval", "low", f"{interval:.2f} s average interval",
                    f"{expected * (1 - tol):.2f}-{expected * (1 + tol):.2f} s",
                    f"Interval longer than expected.{miss_txt}")
            elif interval < expected * (1 - tol):
                add(i, "short_interval", "low", f"{interval:.2f} s average interval",
                    f"{expected * (1 - tol):.2f}-{expected * (1 + tol):.2f} s",
                    "Interval shorter than expected for the configured update rate.")
            ref, k = t[i], 0
        rows.append((i, ts.iloc[i], t[i] - prev_t, d, k if k else np.nan, interval, missing))
        prev_t = t[i]

    result.metrics = pd.DataFrame(rows, columns=cols)
    if not result.metrics.empty:
        result.metrics["record_index"] = telemetry["record_index"].iloc[result.metrics["record_index"]].to_numpy() \
            if "record_index" in telemetry else result.metrics["record_index"]

    _detect_stale(telemetry, t, stale_after, add)
    result.anomalies.sort(key=lambda a: a.record_index)
    return result


def _detect_stale(telemetry, t, stale_after, add):
    """Flag runs of identical GPS content that last at least stale_after seconds."""
    fields = [c for c in ("latitude", "longitude", "altitude", "groundspeed", "course") if c in telemetry]
    values = telemetry[fields].to_numpy(dtype=float)
    run_start_t, flagged = None, False
    for i in range(1, len(telemetry)):
        same = bool(np.all((values[i] == values[i - 1]) | (np.isnan(values[i]) & np.isnan(values[i - 1]))))
        if not same or np.isnan(t[i]) or np.isnan(t[i - 1]):
            run_start_t, flagged = None, False
            continue
        if run_start_t is None:
            run_start_t = t[i - 1]
        duration = t[i] - run_start_t
        if duration >= stale_after and not flagged:
            flagged = True
            add(i, "stale_gps_data", "medium", f"identical GPS content for at least {duration:.1f} s",
                "measurements that change between updates",
                "Position, altitude, speed and course repeat exactly while timestamps advance, which suggests "
                "the receiver output is stale. A stationary receiver can also repeat values.")
