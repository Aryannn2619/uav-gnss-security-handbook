"""Tests for Haversine geometry and the position continuity detector (Phase 3)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.detectors.position_detector import detect_position_anomalies
from src.geo_utils import consecutive_distances_m, haversine_m, initial_bearing_deg
from src.gps_preprocessor import ingest_file

ROOT = Path(__file__).resolve().parent.parent
ONE_DEGREE_M = 2 * np.pi * 6_371_000.0 / 360.0  # about 111,194.9 m


@pytest.fixture(scope="module")
def config():
    return load_config()


def make_telemetry(lats, lons, times, speeds=None):
    """Build the minimal preprocessed frame the detector needs."""
    n = len(lats)
    ts = pd.to_datetime(times)
    df = pd.DataFrame({
        "record_index": np.arange(n), "source_line": np.arange(2, n + 2, dtype=float),
        "timestamp": ts, "latitude": lats, "longitude": lons,
        "groundspeed": speeds if speeds is not None else [15.0] * n})
    df["dt_s"] = df["timestamp"].diff().dt.total_seconds()
    return df


# ---------------------------------------------------------------- geo_utils
def test_haversine_zero_distance():
    assert haversine_m(28.6, 77.2, 28.6, 77.2) == pytest.approx(0.0, abs=1e-6)


def test_haversine_one_degree_latitude():
    assert haversine_m(0, 0, 1, 0) == pytest.approx(ONE_DEGREE_M, abs=1.0)


def test_haversine_longitude_shrinks_with_latitude():
    assert haversine_m(0, 0, 0, 1) == pytest.approx(ONE_DEGREE_M, abs=1.0)
    assert haversine_m(60, 0, 60, 1) == pytest.approx(ONE_DEGREE_M * 0.5, rel=1e-3)


def test_haversine_symmetric_and_vectorised():
    a = haversine_m([10, 20], [30, 40], [11, 21], [31, 41])
    b = haversine_m([11, 21], [31, 41], [10, 20], [30, 40])
    assert a.shape == (2,) and np.allclose(a, b)


def test_haversine_antipodal_is_stable():
    assert haversine_m(0, 0, 0, 180) == pytest.approx(np.pi * 6_371_000.0, rel=1e-9)


def test_consecutive_distances_first_is_nan():
    d = consecutive_distances_m([0, 1, 2], [0, 0, 0])
    assert np.isnan(d[0]) and d[1] == pytest.approx(ONE_DEGREE_M, abs=1.0)


def test_bearing_cardinal_directions():
    assert initial_bearing_deg(0, 0, 1, 0) == pytest.approx(0.0, abs=1e-6)
    assert initial_bearing_deg(0, 0, 0, 1) == pytest.approx(90.0, abs=1e-6)


# ------------------------------------------------------ detector on datasets
def test_normal_dataset_has_no_position_anomalies(config):
    r = detect_position_anomalies(ingest_file(ROOT / "datasets" / "normal_gps.csv", config).telemetry, config)
    assert r.anomalies == [] and r.status == "NORMAL"


def test_position_jump_dataset_detects_single_high_jump(config):
    r = detect_position_anomalies(ingest_file(ROOT / "datasets" / "position_jump.csv", config).telemetry, config)
    assert len(r.anomalies) == 1
    a = r.anomalies[0]
    assert a.anomaly_type == "position_jump" and a.severity == "high"
    assert a.record_index == 150
    assert 700 < r.metrics.loc[150, "distance_m"] < 750


@pytest.mark.parametrize("name", ["gps_dropout", "speed_anomaly", "timestamp_anomaly",
                                  "hdop_anomaly", "invalid_coordinates"])
def test_other_datasets_do_not_raise_position_alarms(config, name):
    """Data gaps, bad speed fields and timestamp faults must not look like position jumps."""
    r = detect_position_anomalies(ingest_file(ROOT / "datasets" / f"{name}.csv", config).telemetry, config)
    assert r.anomalies == []


def test_mixed_dataset_detects_jump(config):
    r = detect_position_anomalies(ingest_file(ROOT / "datasets" / "mixed_anomalies.csv", config).telemetry, config)
    assert [a.anomaly_type for a in r.anomalies] == ["position_jump"]


# ------------------------------------------------------- detector edge cases
def test_empty_and_single_record_do_not_crash(config):
    empty = make_telemetry([], [], [])
    assert detect_position_anomalies(empty, config).anomalies == []
    single = make_telemetry([28.6], [77.2], ["2026-11-20T10:00:00"])
    r = detect_position_anomalies(single, config)
    assert r.anomalies == [] and any("Fewer than two" in n for n in r.notes)


def test_gap_with_consistent_displacement_is_not_flagged(config):
    # 30 s gap, 15 m/s * 30 s = 450 m north: legitimate despite exceeding 150 m
    lat2 = 28.6 + 450 / 111_320.0
    df = make_telemetry([28.6, lat2], [77.2, 77.2], ["2026-11-20T10:00:00", "2026-11-20T10:00:30"])
    assert detect_position_anomalies(df, config).anomalies == []


def test_gap_with_excess_displacement_is_flagged(config):
    lat2 = 28.6 + 3000 / 111_320.0   # 3 km in 30 s = 100 m/s, impossible for this aircraft
    df = make_telemetry([28.6, lat2], [77.2, 77.2], ["2026-11-20T10:00:00", "2026-11-20T10:00:30"])
    r = detect_position_anomalies(df, config)
    assert len(r.anomalies) == 1 and r.anomalies[0].severity == "high"


def test_zero_elapsed_time_never_computes_speed(config):
    lat2 = 28.6 + 500 / 111_320.0
    df = make_telemetry([28.6, lat2], [77.2, 77.2], ["2026-11-20T10:00:00", "2026-11-20T10:00:00"])
    r = detect_position_anomalies(df, config)
    assert np.isnan(r.metrics.loc[1, "implied_speed_mps"])
    assert len(r.anomalies) == 1 and "NOT evaluated" in r.anomalies[0].explanation


def test_negative_elapsed_time_never_computes_speed(config):
    df = make_telemetry([28.6, 28.6001], [77.2, 77.2], ["2026-11-20T10:00:05", "2026-11-20T10:00:00"])
    r = detect_position_anomalies(df, config)
    assert np.isnan(r.metrics.loc[1, "implied_speed_mps"]) and r.anomalies == []


def test_noise_level_motion_is_not_flagged(config):
    df = make_telemetry([28.6, 28.6 + 2 / 111_320.0], [77.2, 77.2],
                        ["2026-11-20T10:00:00", "2026-11-20T10:00:01"], speeds=[0.0, 0.0])
    assert detect_position_anomalies(df, config).anomalies == []


def test_missing_speed_falls_back_to_aircraft_maximum(config):
    lat2 = 28.6 + 200 / 111_320.0     # 200 m in 1 s; allowed with cap 40 m/s = 5 + 40*1.3 = 57 m
    df = make_telemetry([28.6, lat2], [77.2, 77.2], ["2026-11-20T10:00:00", "2026-11-20T10:00:01"],
                        speeds=[np.nan, np.nan])
    assert len(detect_position_anomalies(df, config).anomalies) == 1


def test_corrupted_speed_field_cannot_excuse_a_jump(config):
    lat2 = 28.6 + 600 / 111_320.0
    df = make_telemetry([28.6, lat2], [77.2, 77.2], ["2026-11-20T10:00:00", "2026-11-20T10:00:01"],
                        speeds=[15.0, 5000.0])
    assert len(detect_position_anomalies(df, config).anomalies) == 1


def test_thresholds_come_from_config(config):
    custom = {**config, "position": {**config["position"], "jump_threshold_m": 1.0e6,
                                     "max_implied_speed_mps": 1.0e9}}
    r = detect_position_anomalies(ingest_file(ROOT / "datasets" / "position_jump.csv", custom).telemetry, custom)
    assert r.anomalies == []
