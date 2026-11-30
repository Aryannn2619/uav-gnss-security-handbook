"""Tests for the HDOP, satellite, fix and altitude detectors (Phase 5)."""
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.detectors.altitude_detector import detect_altitude_anomalies
from src.detectors.base import DetectorResult, build_anomaly, contiguous_runs
from src.detectors.fix_detector import detect_fix_anomalies
from src.detectors.hdop_detector import detect_hdop_anomalies
from src.detectors.satellite_detector import detect_satellite_anomalies
from src.gps_preprocessor import ingest_file

ROOT = Path(__file__).resolve().parent.parent
BASE = pd.Timestamp("2026-11-20T10:00:00")


@pytest.fixture(scope="module")
def config():
    return load_config()


def tel(n=30, times=None, **cols):
    """Healthy 1 Hz telemetry; keyword arguments override columns (scalar, list or array)."""
    if times is None:
        times = [BASE + pd.Timedelta(seconds=i) for i in range(n)]
    n = len(times)
    df = pd.DataFrame({
        "record_index": np.arange(n), "source_line": np.arange(2, n + 2, dtype=float),
        "timestamp": pd.to_datetime(times), "latitude": 28.6 + np.arange(n) * 1e-4, "longitude": 77.2,
        "altitude": 200.0 + 0.1 * np.arange(n), "groundspeed": 15.0, "course": 90.0,
        "satellites": 12.0, "hdop": 1.0, "vdop": 1.3, "fix_type": "3D"})
    df["dt_s"] = df["timestamp"].diff().dt.total_seconds()
    for key, value in cols.items():
        df[key] = value
    return df


def types(result):
    return Counter(a.anomaly_type for a in result.anomalies)


def load(config, name):
    return ingest_file(ROOT / "datasets" / f"{name}.csv", config).telemetry


def with_values(base, idx, value):
    arr = np.array(base, dtype=object if isinstance(value, str) else float)
    arr[idx] = value
    return arr


# ----------------------------------------------------------------- helpers
def test_contiguous_runs():
    assert contiguous_runs([0, 1, 1, 0, 1]) == [(1, 2), (4, 4)]
    assert contiguous_runs([]) == [] and contiguous_runs([0, 0]) == []
    assert contiguous_runs([1, 1]) == [(0, 1)]


# -------------------------------------------------------------------- HDOP
@pytest.mark.parametrize("fn", [detect_hdop_anomalies, detect_satellite_anomalies,
                                detect_fix_anomalies, detect_altitude_anomalies])
def test_all_four_quiet_on_normal_dataset(config, fn):
    assert fn(load(config, "normal_gps"), config).anomalies == []


def test_hdop_dataset_reports_episodes_not_every_record(config):
    r = detect_hdop_anomalies(load(config, "hdop_anomaly"), config)
    assert types(r) == {"high_hdop": 2, "rapid_hdop_fluctuation": 2, "sudden_hdop_increase": 1}
    assert len(r.anomalies) == 5
    high = [a for a in r.anomalies if a.anomaly_type == "high_hdop"]
    assert {a.severity for a in high} == {"high"}
    assert 115 <= high[0].record_index <= 130 and "peak" in high[0].observed
    sudden = [a for a in r.anomalies if a.anomaly_type == "sudden_hdop_increase"]
    assert sudden[0].record_index == 250


def test_hdop_warning_level_is_medium_and_critical_is_high(config):
    warn = detect_hdop_anomalies(tel(hdop=with_values([1.0] * 30, slice(10, 15), 3.0)), config)
    crit = detect_hdop_anomalies(tel(hdop=with_values([1.0] * 30, slice(10, 15), 6.0)), config)
    assert [a.severity for a in warn.anomalies if a.anomaly_type == "high_hdop"] == ["medium"]
    assert [a.severity for a in crit.anomalies if a.anomaly_type == "high_hdop"] == ["high"]


def test_hdop_thresholds_are_configurable(config):
    relaxed = {**config, "hdop": {**config["hdop"], "warning": 20.0, "critical": 30.0, "max_step": 50.0}}
    assert not any(a.anomaly_type == "high_hdop"
                   for a in detect_hdop_anomalies(load(config, "hdop_anomaly"), relaxed).anomalies)


def test_missing_and_non_positive_hdop(config):
    values = with_values([1.0] * 30, slice(5, 8), np.nan)
    values[12] = 0.0
    r = detect_hdop_anomalies(tel(hdop=values), config)
    assert types(r)["missing_hdop"] == 2


def test_sudden_hdop_increase_not_evaluated_across_gap(config):
    times = [BASE + pd.Timedelta(seconds=s) for s in (0, 1, 2, 40, 41)]
    r = detect_hdop_anomalies(tel(times=times, hdop=[1.0, 1.0, 1.0, 3.0, 3.0]), config)
    assert "sudden_hdop_increase" not in types(r)


def test_low_hdop_is_not_called_authentic(config):
    r = detect_hdop_anomalies(tel(hdop=0.6), config)
    assert r.anomalies == [] and any("not evidence that GNSS signals are authentic" in n for n in r.notes)


def test_hdop_empty_input(config):
    assert detect_hdop_anomalies(tel(times=[]), config).anomalies == []


# --------------------------------------------------------------- satellites
def test_hdop_dataset_low_satellite_count(config):
    r = detect_satellite_anomalies(load(config, "hdop_anomaly"), config)
    assert types(r) == {"low_satellite_count": 1} and r.anomalies[0].severity == "medium"


def test_low_count_severity_levels(config):
    warn_band = detect_satellite_anomalies(tel(satellites=with_values([12.0] * 30, slice(5, 9), 7.0)), config)
    below_min = detect_satellite_anomalies(tel(satellites=with_values([12.0] * 30, slice(5, 9), 5.0)), config)
    assert warn_band.anomalies[0].severity == "low" and below_min.anomalies[0].severity == "medium"


def drop_at_10(extra=None):
    s = [12.0] * 10 + [6.0] * 20
    return tel(satellites=s, **(extra or {}))


def sudden(result):
    return [a for a in result.anomalies if a.anomaly_type == "sudden_satellite_drop"]


def test_uncorrelated_satellite_drop_is_low(config):
    r = detect_satellite_anomalies(drop_at_10(), config)
    assert [a.severity for a in sudden(r)] == ["low"] and "No correlated" in sudden(r)[0].explanation


def test_drop_with_hdop_rise_is_medium(config):
    r = detect_satellite_anomalies(drop_at_10({"hdop": [1.0] * 10 + [3.0] * 20}), config)
    assert [a.severity for a in sudden(r)] == ["medium"] and "HDOP rose" in sudden(r)[0].explanation


def test_drop_with_fix_loss_is_medium(config):
    r = detect_satellite_anomalies(drop_at_10({"fix_type": ["3D"] * 11 + ["NO_FIX"] * 19}), config)
    assert [a.severity for a in sudden(r)] == ["medium"] and "fix" in sudden(r)[0].explanation


def test_drop_with_position_anomaly_in_context_is_medium(config):
    t = drop_at_10()
    ctx = {"position": DetectorResult("position", [build_anomaly("position", t, 11, "position_jump", "high", "", "", "", "")])}
    r = detect_satellite_anomalies(t, config, context=ctx)
    assert [a.severity for a in sudden(r)] == ["medium"] and "position anomaly" in sudden(r)[0].explanation
    assert any("jamming" in n for n in r.notes)


def test_satellite_missing_values(config):
    r = detect_satellite_anomalies(tel(satellites=with_values([12.0] * 30, slice(3, 6), np.nan)), config)
    assert types(r) == {"missing_satellite_count": 1}


def test_constant_satellite_count_needs_long_period(config):
    assert detect_satellite_anomalies(tel(n=30), config).anomalies == []
    long = [BASE + pd.Timedelta(seconds=i) for i in range(400)]
    r = detect_satellite_anomalies(tel(times=long), config)
    assert types(r) == {"constant_satellite_count": 1} and r.anomalies[0].severity == "low"


def test_satellite_empty_input(config):
    assert detect_satellite_anomalies(tel(times=[]), config).anomalies == []


# --------------------------------------------------------------------- fix
def test_loss_of_fix_is_high_and_episode_based(config):
    r = detect_fix_anomalies(tel(fix_type=["3D"] * 10 + ["NO_FIX"] * 5 + ["3D"] * 15), config)
    assert types(r) == {"loss_of_fix": 1}
    a = r.anomalies[0]
    assert a.severity == "high" and a.record_index == 10 and "5 record(s)" in a.observed
    assert "after 3D" in a.observed


def test_2d_and_unknown_fix(config):
    r = detect_fix_anomalies(tel(fix_type=["3D"] * 5 + ["2D"] * 5 + ["UNKNOWN"] * 5 + ["3D"] * 15), config)
    sev = {a.anomaly_type: a.severity for a in r.anomalies}
    assert sev == {"degraded_fix_2d": "medium", "missing_fix_information": "low"}


def test_fix_flapping_detected(config):
    fx = ["3D"] * 10 + ["2D", "3D", "2D", "3D", "2D", "3D"] + ["3D"] * 14
    assert "fix_instability" in types(detect_fix_anomalies(tel(fix_type=fx), config))


def test_single_fix_change_is_not_instability(config):
    r = detect_fix_anomalies(tel(fix_type=["3D"] * 10 + ["2D"] * 20), config)
    assert "fix_instability" not in types(r)


def test_fix_notes_and_empty(config):
    r = detect_fix_anomalies(tel(), config)
    assert any("3D fix does not guarantee" in n for n in r.notes)
    assert detect_fix_anomalies(tel(times=[]), config).anomalies == []


# ---------------------------------------------------------------- altitude
def test_altitude_discontinuity(config):
    alt = [200.0] * 10 + [300.0] * 20
    r = detect_altitude_anomalies(tel(altitude=alt), config)
    assert types(r) == {"altitude_discontinuity": 1}
    assert r.anomalies[0].record_index == 10 and r.anomalies[0].severity == "medium"


def test_implausible_vertical_speed_below_jump_threshold(config):
    r = detect_altitude_anomalies(tel(altitude=[200.0] * 10 + [220.0] * 20), config)
    assert types(r) == {"implausible_vertical_speed": 1} and r.anomalies[0].severity == "low"


def test_climb_through_gap_is_not_a_discontinuity(config):
    times = [BASE + pd.Timedelta(seconds=s) for s in (0, 1, 2, 32, 33)]
    r = detect_altitude_anomalies(tel(times=times, altitude=[200, 200, 200, 400, 400]), config)
    assert r.anomalies == []     # 200 m in 30 s = 6.7 m/s, within the 12 m/s aircraft limit


def test_missing_altitude_not_zero_and_step_uses_last_valid(config):
    alt = [200.0] * 5 + [np.nan] * 3 + [300.0] * 22
    r = detect_altitude_anomalies(tel(altitude=alt), config)
    assert types(r) == {"missing_altitude": 1, "altitude_discontinuity": 1}
    jump = [a for a in r.anomalies if a.anomaly_type == "altitude_discontinuity"][0]
    assert jump.record_index == 8 and "3 record(s) without altitude" in jump.explanation


def test_baro_disabled_by_default_and_never_invented(config):
    r = detect_altitude_anomalies(tel(), config)
    assert "baro_altitude" not in tel().columns and r.anomalies == []
    enabled = {**config, "altitude": {**config["altitude"], "baro_comparison_enabled": True}}
    r2 = detect_altitude_anomalies(tel(), enabled)
    assert r2.anomalies == [] and any("no usable baro_altitude" in n for n in r2.notes)


def test_baro_comparison_uses_changes_not_absolute_levels(config):
    enabled = {**config, "altitude": {**config["altitude"], "baro_comparison_enabled": True}}
    gnss = 200.0 + 0.1 * np.arange(30)
    same_changes_other_reference = gnss - 50.0           # constant offset: must NOT alarm
    assert detect_altitude_anomalies(tel(altitude=gnss, baro_altitude=same_changes_other_reference), enabled).anomalies == []
    diverging = np.full(30, 150.0)                       # GNSS climbs 40 m+ while baro is flat
    climbing = 200.0 + 10.0 * np.arange(30)
    r = detect_altitude_anomalies(tel(altitude=climbing, baro_altitude=diverging), enabled)
    assert "gnss_baro_altitude_change_mismatch" in types(r)


def test_altitude_empty_input(config):
    assert detect_altitude_anomalies(tel(times=[]), config).anomalies == []


def test_baro_column_survives_preprocessing(config, tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("timestamp,latitude,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type,baro_altitude\n"
                 "2026-11-20T10:00:00,28.6,77.2,215,12.5,90,12,0.9,1.2,3D,160.5\n")
    r = ingest_file(p, config)
    assert r.telemetry.loc[0, "baro_altitude"] == 160.5
