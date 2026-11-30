"""Golden detection matrix: exactly which anomalies each synthetic dataset must produce.

If a detector or threshold change alters these results the test fails, which forces a
conscious decision (update the golden values) instead of silent drift.
"""
import re
from collections import Counter

import pytest

from src.risk_engine import DISCLAIMER

GOLDEN = {
    "normal_gps": {},
    "position_jump": {("position", "position_jump"): 1, ("speed", "speed_position_disagreement"): 1},
    "speed_anomaly": {("acceleration", "excessive_acceleration"): 1, ("acceleration", "excessive_deceleration"): 1,
                      ("speed", "excessive_groundspeed"): 5, ("speed", "negative_groundspeed"): 1,
                      ("speed", "speed_position_disagreement"): 6},
    "timestamp_anomaly": {("timestamp", "backward_timestamp"): 1, ("timestamp", "duplicate_timestamp"): 1,
                          ("timestamp", "long_data_gap"): 1},
    "hdop_anomaly": {("hdop", "high_hdop"): 2, ("hdop", "rapid_hdop_fluctuation"): 2,
                     ("hdop", "sudden_hdop_increase"): 1, ("satellites", "low_satellite_count"): 1},
    "gps_dropout": {("timestamp", "long_data_gap"): 1},
    "invalid_coordinates": {("timestamp", "unexpected_interval"): 1, ("validation", "invalid_records"): 1},
    "mixed_anomalies": {("acceleration", "excessive_acceleration"): 1, ("acceleration", "excessive_deceleration"): 1,
                        ("hdop", "high_hdop"): 2, ("hdop", "rapid_hdop_fluctuation"): 2,
                        ("hdop", "sudden_hdop_increase"): 1, ("position", "position_jump"): 1,
                        ("speed", "excessive_groundspeed"): 5, ("speed", "negative_groundspeed"): 1,
                        ("speed", "speed_position_disagreement"): 7, ("timestamp", "backward_timestamp"): 1,
                        ("timestamp", "duplicate_timestamp"): 1, ("timestamp", "long_data_gap"): 1,
                        ("timestamp", "unexpected_interval"): 1, ("validation", "invalid_records"): 1},
}
ALL = list(GOLDEN)


@pytest.mark.parametrize("name", ALL)
def test_dataset_produces_exactly_the_expected_anomalies(analyze_dataset, name):
    _, _, assessment = analyze_dataset(name)
    found = Counter(zip(assessment.anomalies_df["detector"], assessment.anomalies_df["anomaly_type"]))
    assert dict(found) == GOLDEN[name]


def test_injected_anomalies_are_located_where_they_were_injected(analyze_dataset):
    def at(name, kind):
        return [a.record_index for _, r in analyze_dataset(name)[1] for a in r.anomalies if a.anomaly_type == kind]
    assert at("position_jump", "position_jump") == [150]
    assert at("timestamp_anomaly", "duplicate_timestamp") == [60]
    assert at("timestamp_anomaly", "long_data_gap") == [100]
    assert at("timestamp_anomaly", "backward_timestamp") == [195]
    assert at("gps_dropout", "long_data_gap") == [120]
    assert at("hdop_anomaly", "sudden_hdop_increase") == [250]
    assert at("speed_anomaly", "excessive_groundspeed") == [120, 121, 122, 123, 124]
    assert at("speed_anomaly", "negative_groundspeed") == [160]


@pytest.mark.parametrize("name", ALL)
def test_record_accounting_is_consistent(analyze_dataset, name):
    ing, _, _ = analyze_dataset(name)
    s = ing.summary
    assert s["total_records"] == s["valid_records"] + s["invalid_records"] == len(ing.telemetry) + len(ing.invalid_records)


@pytest.mark.parametrize("name", ALL)
def test_every_anomaly_is_fully_described(analyze_dataset, name):
    ing, _, a = analyze_dataset(name)
    for _, row in a.anomalies_df.iterrows():
        assert row["severity"] in ("low", "medium", "high")
        for field in ("observed", "expected", "explanation", "possible_benign_causes", "event_id", "family"):
            assert isinstance(row[field], str) and row[field].strip(), (name, row["anomaly_type"], field)
        assert -1 <= row["record_index"] < max(len(ing.telemetry), 1)


def test_nothing_is_ever_called_confirmed_spoofing(analyze_dataset):
    negation = re.compile(r"\b(not|nor|never|cannot|neither)\b", re.I)
    for name in ALL:
        _, _, a = analyze_dataset(name)
        texts = [a.interpretation, a.disclaimer, DISCLAIMER]
        texts += [e.context_note for e in a.events]
        texts += list(a.anomalies_df[["observed", "expected", "explanation", "possible_benign_causes"]].to_numpy().ravel())
        for text in texts:
            for sentence in re.split(r"(?<=[.;])\s+", str(text)):
                if "spoof" in sentence.lower():
                    assert negation.search(sentence), f"{name}: {sentence}"


def test_each_dataset_status_reflects_its_nature(analyze_dataset):
    nature = {n: analyze_dataset(n)[2].categories for n in ALL}
    assert nature["normal_gps"] == ["Normal GPS behaviour"]
    assert nature["position_jump"] == ["Suspicious navigation behaviour"]
    assert nature["hdop_anomaly"] == ["Degraded GNSS conditions"]
    assert nature["gps_dropout"] == ["Invalid or missing telemetry"]
    assert len(nature["mixed_anomalies"]) == 3
