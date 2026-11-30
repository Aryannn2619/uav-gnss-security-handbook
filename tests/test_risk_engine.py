"""Tests for the risk assessment engine and report generation (Phase 6)."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.detectors.base import Anomaly, DetectorResult
from src.gps_preprocessor import ingest_file
from src.report_generator import build_report, format_text_summary, write_reports
from src.risk_engine import STATUS_ORDER, analyze, assess_integrity, status_from_score

ROOT = Path(__file__).resolve().parent.parent
T0 = pd.Timestamp("2026-11-20T10:00:00")


@pytest.fixture(scope="module")
def config():
    return load_config()


def anomaly(detector, kind, severity, seconds, idx=None):
    return Anomaly(detector=detector, anomaly_type=kind, severity=severity,
                   timestamp=T0 + pd.Timedelta(seconds=seconds),
                   record_index=int(seconds) if idx is None else idx, source_line=int(seconds) + 2,
                   latitude=28.6, longitude=77.2, observed="obs", expected="exp",
                   explanation=f"{kind} happened", possible_benign_causes=f"benign cause of {kind}")


def results(*anoms):
    by = {}
    for a in anoms:
        by.setdefault(a.detector, []).append(a)
    return [(d.title(), DetectorResult(name=d, anomalies=v)) for d, v in by.items()]


def run_dataset(config, name):
    r = ingest_file(ROOT / "datasets" / f"{name}.csv", config)
    return r, *analyze(r.telemetry, config, r.summary)


# ------------------------------------------------------------- statuses
def test_status_thresholds():
    thr = {"warning": 1.5, "degraded": 5.0, "critical": 12.0}
    assert [status_from_score(s, thr) for s in (0, 1.49, 1.5, 4.99, 5, 11.99, 12)] == \
        ["NORMAL", "NORMAL", "WARNING", "WARNING", "DEGRADED", "DEGRADED", "CRITICAL"]


@pytest.mark.parametrize("name,expected", [
    ("normal_gps", "NORMAL"), ("position_jump", "DEGRADED"), ("speed_anomaly", "DEGRADED"),
    ("timestamp_anomaly", "DEGRADED"), ("hdop_anomaly", "DEGRADED"), ("gps_dropout", "WARNING"),
    ("invalid_coordinates", "WARNING"), ("mixed_anomalies", "CRITICAL")])
def test_dataset_statuses(config, name, expected):
    _, _, assessment = run_dataset(config, name)
    assert assessment.overall_status == expected


def test_normal_dataset_is_clean_and_not_called_authentic(config):
    _, _, a = run_dataset(config, "normal_gps")
    assert a.total_score == 0 and a.events == [] and a.categories == ["Normal GPS behaviour"]
    assert "does not prove" in a.interpretation


def test_no_status_claims_spoofing():
    assert "SPOOFED" not in STATUS_ORDER and not any("SPOOF" in s for s in STATUS_ORDER)


@pytest.mark.parametrize("name", ["position_jump", "speed_anomaly", "hdop_anomaly", "mixed_anomalies"])
def test_interpretation_never_confirms_spoofing(config, name):
    _, _, a = run_dataset(config, name)
    assert "not confirmation of GPS spoofing" in a.interpretation
    for cause in ("multipath", "receiver faults", "power interruptions", "antenna", "interference"):
        assert cause in a.interpretation


# ------------------------------------------------ double counting / grouping
def test_correlated_detectors_in_same_family_are_not_added(config):
    one = assess_integrity(results(anomaly("position", "position_jump", "high", 10)), config)
    three = assess_integrity(results(anomaly("position", "position_jump", "high", 10),
                                     anomaly("speed", "speed_position_disagreement", "medium", 10),
                                     anomaly("acceleration", "excessive_acceleration", "high", 11)), config)
    assert len(three.events) == 1 and three.total_anomalies == 3
    assert three.total_score == one.total_score == 6.0


def test_same_detector_repeated_inside_an_event_counts_once(config):
    a = assess_integrity(results(*[anomaly("speed", "excessive_groundspeed", "high", s) for s in range(10, 15)]), config)
    assert len(a.events) == 1 and a.total_score == 6.0


def test_independent_family_adds_corroboration_only(config):
    a = assess_integrity(results(anomaly("position", "position_jump", "high", 10),
                                 anomaly("hdop", "high_hdop", "high", 12)), config)
    assert len(a.events) == 1
    assert a.total_score == pytest.approx(6.0 + 0.5 * 6.0 * 0.6)   # full + corroboration * (6 * 0.6)


def test_distant_anomalies_are_separate_events_and_add_up(config):
    a = assess_integrity(results(anomaly("position", "position_jump", "high", 10),
                                 anomaly("position", "position_jump", "high", 100)), config)
    assert len(a.events) == 2 and a.total_score == 12.0 and a.overall_status == "CRITICAL"


def test_detector_status_never_exceeds_overall(config):
    for name in ("position_jump", "speed_anomaly", "timestamp_anomaly", "hdop_anomaly", "mixed_anomalies"):
        _, _, a = run_dataset(config, name)
        top = STATUS_ORDER.index(a.overall_status)
        assert all(STATUS_ORDER.index(d["status"]) <= top for d in a.detector_statuses)


# ------------------------------------------------------------ configuration
def test_thresholds_are_configurable(config):
    _, detector_results, _ = run_dataset(config, "position_jump")
    loose = {**config, "risk": {**config["risk"], "status_thresholds": {"warning": 50, "degraded": 60, "critical": 70}}}
    assert assess_integrity(detector_results, loose).overall_status == "NORMAL"


def test_type_weight_override(config):
    base = assess_integrity(results(anomaly("timestamp", "long_data_gap", "medium", 10)), config)
    custom = {**config, "risk": {**config["risk"], "anomaly_type_weights": {"long_data_gap": 20}}}
    assert assess_integrity(results(anomaly("timestamp", "long_data_gap", "medium", 10)), custom).total_score > base.total_score


def test_family_membership_is_configurable(config):
    custom = {**config, "risk": {**config["risk"], "families": {"all": ["position", "hdop"]},
                                 "family_weights": {"all": 1.0}}}
    a = assess_integrity(results(anomaly("position", "position_jump", "high", 10),
                                 anomaly("hdop", "high_hdop", "high", 11)), custom)
    assert a.total_score == 6.0       # same family now, so no corroboration credit


# -------------------------------------------------- nature of the findings
def test_signal_quality_only_is_degraded_conditions(config):
    _, _, a = run_dataset(config, "hdop_anomaly")
    assert a.categories == ["Degraded GNSS conditions"]
    assert all("Only signal-quality" in e.context_note for e in a.events)


def test_position_jump_without_signal_degradation_says_cause_unknown(config):
    _, _, a = run_dataset(config, "position_jump")
    note = a.events[0].context_note
    assert "No accompanying HDOP" in note and "nor indicates spoofing" in note


def test_mixed_dataset_has_all_three_categories(config):
    _, _, a = run_dataset(config, "mixed_anomalies")
    assert len(a.categories) == 3


# ------------------------------------------------- invalid / missing telemetry
def test_no_valid_records_is_critical(config, tmp_path):
    p = tmp_path / "empty.csv"
    p.write_text("")
    r = ingest_file(p, config)
    _, a = analyze(r.telemetry, config, r.summary)
    assert a.overall_status == "CRITICAL"
    assert a.events[0].anomaly_types == ["no_usable_telemetry"]


def test_invalid_fraction_sets_validation_severity(config):
    sev = lambda inv: assess_integrity([], config, {"total_records": 1000, "valid_records": 1000 - inv,
                                                    "invalid_records": inv, "missing_columns": []}).anomalies_df["severity"].iloc[0]
    assert (sev(2), sev(20), sev(200)) == ("low", "medium", "high")


def test_missing_columns_are_reported(config):
    a = assess_integrity([], config, {"total_records": 5, "valid_records": 5, "invalid_records": 0,
                                      "missing_columns": ["hdop"]})
    assert "missing_columns" in a.anomalies_df["anomaly_type"].tolist()


def test_empty_assessment_does_not_crash(config):
    a = assess_integrity([], config)
    assert a.overall_status == "NORMAL" and a.total_anomalies == 0


# ------------------------------------------------------------------ reports
def test_every_anomaly_belongs_to_one_event(config):
    _, _, a = run_dataset(config, "mixed_anomalies")
    assert len(a.anomalies_df) == a.total_anomalies
    assert set(a.anomalies_df["event_id"]) == {e.event_id for e in a.events}
    assert sum(e.anomaly_count for e in a.events) == a.total_anomalies


def test_write_reports_creates_valid_csv_and_json(config, tmp_path):
    r, _, a = run_dataset(config, "mixed_anomalies")
    csv_path, events_path, json_path = write_reports(tmp_path, "mixed", r, a, config)
    assert "event_id" in pd.read_csv(csv_path).columns and len(pd.read_csv(events_path)) == len(a.events)
    data = json.loads(json_path.read_text())
    assert data["overall_status"] == "CRITICAL" and data["file"] == "mixed_anomalies.csv"
    assert "not confirmation of GPS spoofing" in data["disclaimer"]
    assert len(data["anomalies"]) == a.total_anomalies and data["events"][0]["possible_benign_causes"]
    assert "SYNTHETIC" in data["data_origin"]


def test_build_report_is_json_serialisable(config):
    r, _, a = run_dataset(config, "position_jump")
    json.dumps(build_report(r, a, config))


def test_text_summary_contents(config):
    _, _, a = run_dataset(config, "position_jump")
    text = format_text_summary(a)
    for needle in ("Overall status : DEGRADED", "Detector status:", "benign?", "NOT confirmation", "[E01]"):
        assert needle.lower() in text.lower()
