"""Tests for the timestamp anomaly detector (Phase 4)."""
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.detectors.timestamp_detector import detect_timestamp_anomalies
from src.gps_preprocessor import ingest_file

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def config():
    return load_config()


def types(result):
    return Counter(a.anomaly_type for a in result.anomalies)


def make(times, **cols):
    n = len(times)
    df = pd.DataFrame({"record_index": np.arange(n), "source_line": np.arange(2, n + 2, dtype=float),
                       "timestamp": pd.to_datetime(times, format="ISO8601"), "latitude": np.linspace(28.6, 28.61, n),
                       "longitude": 77.2, "altitude": np.linspace(200, 210, n),
                       "groundspeed": 15.0, "course": 90.0})
    for k, v in cols.items():
        df[k] = v
    return df


def secs(*values):
    return [f"2026-11-20T10:00:00" if v == 0 else (pd.Timestamp("2026-11-20T10:00:00") + pd.Timedelta(seconds=v)).isoformat()
            for v in values]


def load(config, name):
    return ingest_file(ROOT / "datasets" / f"{name}.csv", config).telemetry


def test_normal_dataset_has_no_timestamp_anomalies(config):
    assert detect_timestamp_anomalies(load(config, "normal_gps"), config).anomalies == []


def test_timestamp_dataset_finds_exactly_the_three_injected_faults(config):
    r = detect_timestamp_anomalies(load(config, "timestamp_anomaly"), config)
    assert types(r) == {"duplicate_timestamp": 1, "long_data_gap": 1, "backward_timestamp": 1}
    assert [a.record_index for a in r.anomalies] == [60, 100, 195]


def test_backward_timestamp_does_not_cause_false_gap_on_next_record(config):
    r = detect_timestamp_anomalies(load(config, "timestamp_anomaly"), config)
    after = [a for a in r.anomalies if a.record_index == 196]
    assert after == []


def test_dropout_dataset_reports_one_long_gap_with_missing_estimate(config):
    r = detect_timestamp_anomalies(load(config, "gps_dropout"), config)
    assert types(r) == {"long_data_gap": 1}
    assert "30 record(s)" in r.anomalies[0].explanation


def test_removed_invalid_records_appear_as_a_gap(config):
    r = detect_timestamp_anomalies(load(config, "invalid_coordinates"), config)
    assert types(r) == {"unexpected_interval": 1}
    assert "4 record(s)" in r.anomalies[0].explanation


def test_mixed_dataset_contains_all_timestamp_fault_types(config):
    c = types(detect_timestamp_anomalies(load(config, "mixed_anomalies"), config))
    assert {"duplicate_timestamp", "backward_timestamp", "long_data_gap"} <= set(c)


def test_two_second_gap_is_low_severity_missing_record(config):
    r = detect_timestamp_anomalies(make(secs(0, 1, 3, 4)), config)
    a = r.anomalies[0]
    assert a.anomaly_type == "unexpected_interval" and a.severity == "low" and "1 record(s)" in a.explanation


def test_short_interval_flagged(config):
    r = detect_timestamp_anomalies(make(secs(0, 1, 1.2, 2.2)), config)
    assert "short_interval" in types(r)


def test_severities(config):
    r = detect_timestamp_anomalies(make(secs(0, 1, 1, 0.5, 2, 20)), config)
    sev = {a.anomaly_type: a.severity for a in r.anomalies}
    assert sev["duplicate_timestamp"] == "medium" and sev["backward_timestamp"] == "high"
    assert sev["long_data_gap"] == "medium"


def test_expected_rate_is_configurable(config):
    fast = {**config, "sampling": {**config["sampling"], "expected_rate_hz": 5.0}}
    ok = make([(pd.Timestamp("2026-11-20T10:00:00") + pd.Timedelta(milliseconds=200 * i)).isoformat() for i in range(6)])
    assert detect_timestamp_anomalies(ok, fast).anomalies == []
    assert detect_timestamp_anomalies(ok, config).anomalies != []   # 5 Hz data looks too fast at 1 Hz


def test_invalid_rate_falls_back_safely(config):
    bad = {**config, "sampling": {**config["sampling"], "expected_rate_hz": 0}}
    r = detect_timestamp_anomalies(make(secs(0, 1, 2)), bad)
    assert r.anomalies == [] and any("defaulting" in n for n in r.notes)


def test_stale_gps_data_detected(config):
    r = detect_timestamp_anomalies(make(secs(0, 1, 2, 3, 4, 5), latitude=28.6, longitude=77.2,
                                        altitude=200.0, groundspeed=15.0, course=90.0), config)
    stale = [a for a in r.anomalies if a.anomaly_type == "stale_gps_data"]
    assert len(stale) == 1 and stale[0].record_index == 3


def test_changing_data_is_not_stale(config):
    assert detect_timestamp_anomalies(make(secs(0, 1, 2, 3, 4, 5)), config).anomalies == []


def test_missing_timestamp_value_does_not_crash(config):
    df = make(secs(0, 1, 2, 3))
    df.loc[2, "timestamp"] = pd.NaT
    r = detect_timestamp_anomalies(df, config)
    assert "missing_timestamp" in types(r)


def test_empty_and_single_record_inputs(config):
    assert detect_timestamp_anomalies(make([]), config).anomalies == []
    r = detect_timestamp_anomalies(make(secs(0)), config)
    assert r.anomalies == [] and any("Fewer than two" in n for n in r.notes)
