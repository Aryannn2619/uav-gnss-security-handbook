"""Tests for the speed and acceleration detectors (Phase 4)."""
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.detectors.acceleration_detector import detect_acceleration_anomalies
from src.detectors.speed_detector import detect_speed_anomalies
from src.gps_preprocessor import ingest_file

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def config():
    return load_config()


def types(result):
    return Counter(a.anomaly_type for a in result.anomalies)


def telemetry_from(speeds, times=None, step_m=None):
    """Telemetry moving north; step_m defaults to speed*dt so positions agree with speeds."""
    n = len(speeds)
    times = times if times is not None else [f"2026-11-20T10:00:{i:02d}" for i in range(n)]
    ts = pd.to_datetime(times, format="ISO8601")
    dt = ts.to_series().diff().dt.total_seconds().to_numpy()
    lat = [28.6]
    for i in range(1, n):
        dist = step_m if step_m is not None else (0.0 if np.isnan(speeds[i]) else speeds[i]) * dt[i]
        lat.append(lat[-1] + dist / 111_320.0)
    df = pd.DataFrame({"record_index": np.arange(n), "source_line": np.arange(2, n + 2, dtype=float),
                       "timestamp": ts, "latitude": lat[:n], "longitude": [77.2] * n,
                       "groundspeed": speeds})
    df["dt_s"] = df["timestamp"].diff().dt.total_seconds()
    return df


def load(config, name):
    return ingest_file(ROOT / "datasets" / f"{name}.csv", config).telemetry


# ------------------------------------------------------------------- speed
def test_normal_dataset_has_no_speed_or_acceleration_anomalies(config):
    t = load(config, "normal_gps")
    assert detect_speed_anomalies(t, config).anomalies == []
    assert detect_acceleration_anomalies(t, config).anomalies == []


def test_speed_dataset_flags_impossible_and_negative_values(config):
    c = types(detect_speed_anomalies(load(config, "speed_anomaly"), config))
    assert c["excessive_groundspeed"] == 5
    assert c["negative_groundspeed"] == 1
    assert c["speed_position_disagreement"] >= 5


def test_excessive_speed_is_high_severity(config):
    r = detect_speed_anomalies(load(config, "speed_anomaly"), config)
    assert {a.severity for a in r.anomalies if a.anomaly_type == "excessive_groundspeed"} == {"high"}


def test_position_jump_shows_up_as_single_speed_position_disagreement(config):
    r = detect_speed_anomalies(load(config, "position_jump"), config)
    assert [(a.anomaly_type, a.record_index) for a in r.anomalies] == [("speed_position_disagreement", 150)]


def test_aircraft_limit_comes_from_config(config):
    t = telemetry_from([15.0, 15.0, 25.0, 25.0, 15.0])
    assert not any(a.anomaly_type == "excessive_groundspeed" for a in detect_speed_anomalies(t, config).anomalies)
    tight = {**config, "speed": {**config["speed"], "max_groundspeed_mps": 20.0}}
    assert types(detect_speed_anomalies(t, tight))["excessive_groundspeed"] == 2


def test_sudden_increase_and_decrease(config):
    t = telemetry_from([15.0, 15.0, 30.0, 15.0, 15.0])
    c = types(detect_speed_anomalies(t, config))
    assert c["sudden_speed_increase"] == 1 and c["sudden_speed_decrease"] == 1


def test_step_across_data_gap_is_not_evaluated(config):
    t = telemetry_from([15.0, 35.0], times=["2026-11-20T10:00:00", "2026-11-20T10:00:30"])
    assert not any(a.anomaly_type.startswith("sudden") for a in detect_speed_anomalies(t, config).anomalies)


def test_out_of_range_endpoint_does_not_duplicate_step_alarms(config):
    t = telemetry_from([15.0, 95.0, 15.0], step_m=15.0)
    c = types(detect_speed_anomalies(t, config))
    assert c["excessive_groundspeed"] == 1 and c["sudden_speed_increase"] == 0 and c["sudden_speed_decrease"] == 0


def test_missing_speeds_are_skipped_not_zero(config):
    t = telemetry_from([15.0, np.nan, 15.0, 15.0], step_m=15.0)
    r = detect_speed_anomalies(t, config)
    assert r.anomalies == [] and any("no groundspeed" in n for n in r.notes)


def test_zero_elapsed_time_skips_step_and_disagreement(config):
    t = telemetry_from([15.0, 40.0], times=["2026-11-20T10:00:00", "2026-11-20T10:00:00"], step_m=15.0)
    assert detect_speed_anomalies(t, config).anomalies == []


def test_speed_detector_handles_empty_input(config):
    assert detect_speed_anomalies(telemetry_from([]), config).anomalies == []


# ------------------------------------------------------------ acceleration
def test_speed_dataset_flags_acceleration_and_deceleration(config):
    c = types(detect_acceleration_anomalies(load(config, "speed_anomaly"), config))
    assert c["excessive_acceleration"] == 1 and c["excessive_deceleration"] == 1


def test_acceleration_value_and_severity(config):
    r = detect_acceleration_anomalies(telemetry_from([15.0, 30.0], step_m=15.0), config)
    a = r.anomalies[0]
    assert a.anomaly_type == "excessive_acceleration" and a.severity == "high"   # 14.5 > 2 * 6
    assert r.metrics.loc[1, "acceleration_mps2"] == pytest.approx(15.0)


def test_deceleration_medium_severity(config):
    r = detect_acceleration_anomalies(telemetry_from([30.0, 15.0], step_m=15.0), config)
    assert r.anomalies[0].anomaly_type == "excessive_deceleration" and r.anomalies[0].severity == "medium"


def test_noise_sized_speed_change_is_ignored(config):
    t = telemetry_from([15.0, 15.4], times=["2026-11-20T10:00:00.000", "2026-11-20T10:00:00.200"], step_m=3.0)
    assert detect_acceleration_anomalies(t, config).anomalies == []


def test_too_short_interval_is_not_evaluated(config):
    t = telemetry_from([15.0, 40.0], times=["2026-11-20T10:00:00.000", "2026-11-20T10:00:00.100"], step_m=2.0)
    assert detect_acceleration_anomalies(t, config).anomalies == []


def test_acceleration_skips_gaps_zero_dt_and_missing(config):
    gap = telemetry_from([15.0, 40.0], times=["2026-11-20T10:00:00", "2026-11-20T10:00:30"], step_m=400.0)
    same = telemetry_from([15.0, 40.0], times=["2026-11-20T10:00:00", "2026-11-20T10:00:00"], step_m=15.0)
    miss = telemetry_from([15.0, np.nan], step_m=15.0)
    for t in (gap, same, miss):
        assert detect_acceleration_anomalies(t, config).anomalies == []


def test_acceleration_notes_state_it_is_not_an_accelerometer(config):
    r = detect_acceleration_anomalies(load(config, "normal_gps"), config)
    assert any("not equivalent to accelerometer" in n for n in r.notes)
