"""Tests for CSV loading, validation and preprocessing (Phase 2)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.config_loader import load_config
from src.data_validator import normalize_fix_type, validate_dataframe
from src.gps_preprocessor import ingest_file

ROOT = Path(__file__).resolve().parent.parent
HEADER = "timestamp,latitude,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type\n"
GOOD = "2026-11-20T10:00:00,28.6139,77.2090,215,12.5,90,12,0.9,1.2,3D\n"


@pytest.fixture(scope="module")
def config():
    return load_config()


def write_csv(tmp_path, text, name="t.csv"):
    path = tmp_path / name
    path.write_text(text)
    return path


def test_normal_dataset_is_fully_valid(config):
    r = ingest_file(ROOT / "datasets" / "normal_gps.csv", config)
    assert r.summary["total_records"] == 300
    assert r.summary["valid_records"] == 300
    assert r.summary["invalid_records"] == 0
    assert "SYNTHETIC" in r.origin


def test_invalid_coordinates_are_separated_not_discarded(config):
    r = ingest_file(ROOT / "datasets" / "invalid_coordinates.csv", config)
    assert r.summary["invalid_records"] == 4
    assert r.summary["valid_records"] == 296
    text = " ".join(r.invalid_records["validation_errors"])
    assert "latitude" in text and "longitude" in text


def test_missing_value_is_nan_not_zero(config, tmp_path):
    path = write_csv(tmp_path, HEADER + "2026-11-20T10:00:00,28.6,77.2,,12.5,90,12,0.9,1.2,3D\n")
    r = ingest_file(path, config)
    assert r.summary["valid_records"] == 1
    assert np.isnan(r.telemetry.loc[0, "altitude"])
    assert (r.issues["column"] == "altitude").any()


def test_negative_speed_kept_with_warning(config, tmp_path):
    path = write_csv(tmp_path, HEADER + "2026-11-20T10:00:00,28.6,77.2,215,-3.0,90,12,0.9,1.2,3D\n")
    r = ingest_file(path, config)
    assert r.telemetry.loc[0, "groundspeed"] == -3.0
    assert (r.issues["severity"] == "warning").any()


def test_empty_file_does_not_crash(config, tmp_path):
    r = ingest_file(write_csv(tmp_path, ""), config)
    assert r.summary["total_records"] == 0
    assert any("empty" in m.lower() for m in r.messages)
    assert r.telemetry.empty


def test_header_only_file(config, tmp_path):
    r = ingest_file(write_csv(tmp_path, HEADER), config)
    assert r.summary["total_records"] == 0
    assert any("no data" in m.lower() for m in r.messages)


def test_file_not_found(config, tmp_path):
    r = ingest_file(tmp_path / "nope.csv", config)
    assert r.telemetry.empty
    assert any("not found" in m.lower() for m in r.messages)


def test_missing_required_column(config, tmp_path):
    text = "timestamp,latitude,longitude,altitude,groundspeed,course,satellites,vdop,fix_type\n" \
           "2026-11-20T10:00:00,28.6,77.2,215,12.5,90,12,1.2,3D\n"
    r = ingest_file(write_csv(tmp_path, text), config)
    assert "hdop" in r.summary["missing_columns"]
    assert any("hdop" in m for m in r.messages)
    assert np.isnan(r.telemetry.loc[0, "hdop"])


def test_missing_latitude_column_marks_rows_invalid(config, tmp_path):
    text = "timestamp,longitude\n2026-11-20T10:00:00,77.2\n"
    r = ingest_file(write_csv(tmp_path, text), config)
    assert r.summary["valid_records"] == 0
    assert r.summary["invalid_records"] == 1


def test_malformed_row_wrong_field_count_is_preserved(config, tmp_path):
    r = ingest_file(write_csv(tmp_path, HEADER + GOOD + "2026-11-20T10:00:01,28.6,77.2\n"), config)
    assert r.summary["valid_records"] == 1
    assert r.summary["invalid_records"] == 1
    assert "malformed" in r.invalid_records.loc[0, "validation_errors"]


def test_nan_tokens_and_garbage_do_not_crash(config, tmp_path):
    text = HEADER + "2026-11-20T10:00:00,NaN,77.2,215,12.5,90,12,0.9,1.2,3D\n" \
                    "garbage,28.6,77.2,215,12.5,90,12,0.9,1.2,3D\n" + GOOD
    r = ingest_file(write_csv(tmp_path, text), config)
    assert r.summary["valid_records"] == 1
    assert r.summary["invalid_records"] == 2


def test_numeric_rules_for_hdop_and_satellites(config):
    df = pd.DataFrame([{"timestamp": "2026-11-20T10:00:00", "latitude": "28.6", "longitude": "77.2",
                        "altitude": "1", "groundspeed": "1", "course": "1", "satellites": "-2",
                        "hdop": "0", "vdop": "1", "fix_type": "3D"}])
    res = validate_dataframe(df, config)
    msgs = " ".join(i.message for i in res.issues)
    assert "HDOP must be positive" in msgs
    assert "negative satellite count" in msgs
    assert len(res.valid_df) == 1


def test_latitude_and_longitude_boundaries(config):
    rows = [("90", "180"), ("-90", "-180"), ("90.0001", "0"), ("0", "180.5")]
    df = pd.DataFrame([{"timestamp": "2026-11-20T10:00:00", "latitude": a, "longitude": b,
                        "altitude": "1", "groundspeed": "1", "course": "1", "satellites": "9",
                        "hdop": "1", "vdop": "1", "fix_type": "3D"} for a, b in rows])
    res = validate_dataframe(df, config)
    assert len(res.valid_df) == 2 and len(res.invalid_df) == 2


def test_timestamp_anomalies_preserved_in_file_order(config):
    r = ingest_file(ROOT / "datasets" / "timestamp_anomaly.csv", config)
    assert r.summary["invalid_records"] == 0           # validator does not judge timing
    assert (r.telemetry["dt_s"] == 0).any()            # duplicate kept
    assert (r.telemetry["dt_s"] < 0).any()             # backward step kept
    assert (r.telemetry["dt_s"] > 1.5).any()           # gap kept


def test_fix_type_normalisation():
    assert normalize_fix_type("3d") == "3D"
    assert normalize_fix_type("No Fix") == "NO_FIX"
    assert normalize_fix_type(None) == "UNKNOWN"
    assert normalize_fix_type("weird") == "UNKNOWN"
