"""End-to-end scenarios: realistic faults written as CSV files and analysed from file to assessment.

These cover the fault types that the bundled datasets do not contain (fix loss, altitude
faults, barometric comparison, unit errors, stale data, correlated satellite drops).
"""
import copy

import pandas as pd
import pytest

import generate_datasets as gen
from src.gps_preprocessor import ingest_file
from src.risk_engine import analyze


def scenario(tmp_path, cfg, mutate=None, n=60, seed=11, baro=None, config=None):
    """Write a (mutated) clean flight to CSV, run the whole pipeline, return the assessment."""
    rows = gen.generate_normal_flight(seed=seed, n=n)
    if mutate:
        mutate(rows)
    path = tmp_path / "scenario.csv"
    if baro is None:
        gen.write_csv(rows, path)
    else:
        df = pd.DataFrame(rows)
        df["baro_altitude"] = baro(df)
        df.to_csv(path, index=False)
    config = config or cfg
    ing = ingest_file(path, config)
    results, assessment = analyze(ing.telemetry, config, ing.summary)
    return ing, results, assessment


def kinds(assessment, detector=None):
    df = assessment.anomalies_df
    return set(df[df["detector"] == detector]["anomaly_type"] if detector else df["anomaly_type"])


def test_clean_scenario_is_normal(cfg, tmp_path):
    _, _, a = scenario(tmp_path, cfg)
    assert a.overall_status == "NORMAL" and a.total_anomalies == 0


def test_loss_of_fix_with_textual_fix_names(cfg, tmp_path):
    def mutate(rows):
        for r in rows[20:25]:
            r["fix_type"] = "No Fix"            # normalised to NO_FIX by the preprocessor
    ing, _, a = scenario(tmp_path, cfg, mutate)
    assert set(ing.telemetry["fix_type"]) == {"3D", "NO_FIX"}
    loss = a.anomalies_df[a.anomalies_df["anomaly_type"] == "loss_of_fix"].iloc[0]
    assert loss["severity"] == "high" and loss["record_index"] == 20 and "5 record(s)" in loss["observed"]
    assert a.overall_status == "WARNING" and a.categories == ["Degraded GNSS conditions"]


def test_2d_fix_period(cfg, tmp_path):
    def mutate(rows):
        for r in rows[30:40]:
            r["fix_type"] = "2d"
    _, _, a = scenario(tmp_path, cfg, mutate)
    assert kinds(a, "fix") == {"degraded_fix_2d"}


def test_altitude_jump_from_csv(cfg, tmp_path):
    def mutate(rows):
        for r in rows[30:]:
            r["altitude"] = f"{float(r['altitude']) + 300:.1f}"
    _, _, a = scenario(tmp_path, cfg, mutate)
    assert kinds(a, "altitude") == {"altitude_discontinuity"}


def test_missing_altitude_values_stay_missing(cfg, tmp_path):
    def mutate(rows):
        for r in rows[10:15]:
            r["altitude"] = ""
    ing, _, a = scenario(tmp_path, cfg, mutate)
    assert ing.telemetry["altitude"].isna().sum() == 5
    assert "missing_altitude" in kinds(a, "altitude")


def test_baro_comparison_flags_gnss_only_altitude_fault(cfg, tmp_path):
    enabled = copy.deepcopy(cfg)
    enabled["altitude"]["baro_comparison_enabled"] = True
    enabled["altitude"]["max_jump_m"] = 1e6                      # isolate the baro check
    enabled["altitude"]["max_vertical_speed_mps"] = 1e6

    def mutate(rows):                                            # GNSS altitude ramps up 15 m per second...
        for i, r in enumerate(rows[20:], start=0):
            r["altitude"] = f"{float(r['altitude']) + 15 * i:.1f}"
    flat_baro = lambda df: 150.0                                 # ...while the barometer stays flat
    _, _, a = scenario(tmp_path, enabled, mutate, baro=flat_baro, config=enabled)
    assert "gnss_baro_altitude_change_mismatch" in kinds(a, "altitude")


def test_baro_with_different_reference_level_is_not_a_fault(cfg, tmp_path):
    enabled = copy.deepcopy(cfg)
    enabled["altitude"]["baro_comparison_enabled"] = True
    offset_baro = lambda df: df["altitude"].astype(float) - 55.0   # same changes, other reference level
    _, _, a = scenario(tmp_path, enabled, baro=offset_baro, config=enabled)
    assert a.total_anomalies == 0


def test_baro_ignored_when_disabled_by_default(cfg, tmp_path):
    flat = lambda df: 150.0
    ing, results, a = scenario(tmp_path, cfg, baro=flat)
    assert "baro_altitude" in ing.telemetry.columns and a.total_anomalies == 0


def test_speed_reported_in_wrong_units_is_caught(cfg, tmp_path):
    def mutate(rows):                                            # km/h written into a m/s field
        for r in rows:
            r["groundspeed"] = f"{float(r['groundspeed']) * 3.6:.1f}"
    _, _, a = scenario(tmp_path, cfg, mutate)
    assert {"excessive_groundspeed", "speed_position_disagreement"} <= kinds(a, "speed")
    assert a.categories == ["Suspicious navigation behaviour"]


def test_stale_receiver_output_is_caught(cfg, tmp_path):
    def mutate(rows):
        frozen = dict(rows[30])
        for r in rows[31:40]:
            for key in ("latitude", "longitude", "altitude", "groundspeed", "course"):
                r[key] = frozen[key]
    _, _, a = scenario(tmp_path, cfg, mutate)
    assert "stale_gps_data" in kinds(a, "timestamp")


def test_satellite_drop_with_hdop_rise_is_correlated(cfg, tmp_path):
    def mutate(rows):
        for r in rows[30:]:
            r["satellites"], r["hdop"], r["vdop"] = 6, "3.00", "4.00"
    _, _, a = scenario(tmp_path, cfg, mutate)
    drop = a.anomalies_df[a.anomalies_df["anomaly_type"] == "sudden_satellite_drop"].iloc[0]
    assert drop["severity"] == "medium" and "HDOP rose" in drop["explanation"]
    assert "jamming" not in drop["explanation"].lower() or "not proof of jamming" in drop["explanation"].lower()
    event = next(e for e in a.events if e.event_id == drop["event_id"])
    assert {"satellites", "hdop"} <= set(event.detectors)


def test_satellite_drop_without_other_evidence_stays_low(cfg, tmp_path):
    def mutate(rows):
        for r in rows[30:]:
            r["satellites"] = 6                  # a drop of 4+ from the 10-14 baseline; HDOP unchanged
    _, _, a = scenario(tmp_path, cfg, mutate)
    drop = a.anomalies_df[a.anomalies_df["anomaly_type"] == "sudden_satellite_drop"].iloc[0]
    assert drop["severity"] == "low"


def test_position_jump_plus_hdop_spike_is_one_corroborated_event(cfg, tmp_path):
    def mutate(rows):
        gen.inject_position_jump(rows, at=30)
        for r in rows[30:33]:
            r["hdop"] = "8.00"
    _, _, a = scenario(tmp_path, cfg, mutate)
    assert len(a.events) == 1 and set(a.events[0].families) == {"kinematic", "signal_quality"}
    assert "Signal-quality degradation accompanied" in a.events[0].context_note
    assert a.overall_status in ("DEGRADED", "CRITICAL")


def test_everything_wrong_is_critical_but_never_spoofing(cfg, tmp_path):
    def mutate(rows):
        gen.inject_invalid_coordinates(rows, base=5)
        gen.inject_speed_anomaly(rows, start=10, length=3)
        gen.inject_position_jump(rows, at=25)
        gen.inject_hdop_anomaly(rows, ramp=(30, 50), spike_at=52)
        gen.inject_timestamp_anomaly(rows, dup_at=15, gap=(40, 45), back_at=55)
    _, _, a = scenario(tmp_path, cfg, mutate, n=70)
    assert a.overall_status == "CRITICAL" and len(a.categories) == 3
    assert "not confirmation of GPS spoofing" in a.interpretation
