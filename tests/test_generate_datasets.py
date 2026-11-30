"""Tests for the synthetic dataset generator."""
import numpy as np
import pandas as pd
import pytest

import generate_datasets as gen
from src.geo_utils import haversine_m

EXPECTED_LINES = {"normal_gps": 301, "position_jump": 301, "speed_anomaly": 301, "timestamp_anomaly": 296,
                  "hdop_anomaly": 301, "gps_dropout": 271, "invalid_coordinates": 301, "mixed_anomalies": 296}


def test_generate_all_writes_the_eight_expected_files(tmp_path):
    paths = gen.generate_all(tmp_path)
    assert sorted(p.stem for p in paths) == sorted(EXPECTED_LINES)
    for p in paths:
        lines = p.read_text().splitlines()
        assert len(lines) == EXPECTED_LINES[p.stem], p.name
        assert lines[0] == ",".join(gen.COLUMNS)


def test_generation_is_reproducible(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    gen.generate_all(a)
    gen.generate_all(b)
    for name in EXPECTED_LINES:
        assert (a / f"{name}.csv").read_bytes() == (b / f"{name}.csv").read_bytes()


def test_committed_datasets_match_the_generator(tmp_path, project_root):
    gen.generate_all(tmp_path)
    for name in EXPECTED_LINES:
        assert (tmp_path / f"{name}.csv").read_bytes() == (project_root / "datasets" / f"{name}.csv").read_bytes(), \
            f"datasets/{name}.csv is out of date; run python generate_datasets.py"


def test_seed_changes_the_data():
    assert gen.generate_normal_flight(seed=1) != gen.generate_normal_flight(seed=2)
    assert gen.generate_normal_flight(seed=3) == gen.generate_normal_flight(seed=3)


def test_generator_declares_data_is_synthetic():
    assert "SYNTHETIC" in gen.__doc__ and "NOT real" in gen.__doc__


def test_normal_flight_is_physically_plausible():
    df = pd.DataFrame(gen.generate_normal_flight(seed=7)).astype(
        {"latitude": float, "longitude": float, "altitude": float, "groundspeed": float,
         "satellites": int, "hdop": float, "vdop": float})
    ts = pd.to_datetime(df["timestamp"])
    assert (ts.diff().dropna() == pd.Timedelta(seconds=1)).all()
    assert df["groundspeed"].between(9, 21).all() and df["hdop"].between(0.5, 1.5).all()
    assert df["satellites"].between(10, 14).all() and (df["fix_type"] == "3D").all()
    step = haversine_m(df["latitude"][:-1].to_numpy(), df["longitude"][:-1].to_numpy(),
                       df["latitude"][1:].to_numpy(), df["longitude"][1:].to_numpy())
    assert np.abs(step - df["groundspeed"][1:].to_numpy()).max() < 8      # positions agree with speed


def test_position_jump_injection_size():
    rows = gen.generate_normal_flight(seed=2)
    gen.inject_position_jump(rows)
    d = haversine_m(float(rows[149]["latitude"]), float(rows[149]["longitude"]),
                    float(rows[150]["latitude"]), float(rows[150]["longitude"]))
    assert 700 < d < 750


def test_invalid_coordinate_injection_covers_each_failure_type():
    rows = gen.generate_normal_flight(seed=7)
    gen.inject_invalid_coordinates(rows)
    assert rows[80]["latitude"] == "95.200000" and rows[81]["longitude"] == "-200.500000"
    assert rows[82]["latitude"] == "" and rows[83]["longitude"] == "abc"


def test_dropout_and_timestamp_injections_remove_records():
    rows = gen.generate_normal_flight(seed=6)
    gen.inject_gps_dropout(rows)
    assert len(rows) == 270
    rows = gen.generate_normal_flight(seed=4)
    gen.inject_timestamp_anomaly(rows)
    assert len(rows) == 295 and rows[60]["timestamp"] == rows[59]["timestamp"]


def test_injections_tolerate_already_malformed_rows():
    rows = gen.generate_normal_flight(seed=8)
    gen.inject_invalid_coordinates(rows, base=150)
    gen.inject_position_jump(rows, at=100)           # must skip the unparsable rows, not crash
    assert rows[152]["latitude"] == ""


@pytest.mark.parametrize("n", [1, 2, 10])
def test_small_flights_generate(n):
    assert len(gen.generate_normal_flight(seed=1, n=n)) == n
