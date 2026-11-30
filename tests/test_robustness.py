"""Hostile-input, fuzz and performance tests.

The application must never crash on bad telemetry, must account for every record, and
must never silently turn missing values into zeros.
"""
import json
import random
import time

import numpy as np
import pytest

import generate_datasets as gen
from src.gps_preprocessor import ingest_file
from src.report_generator import build_report, format_text_summary
from src.risk_engine import STATUS_ORDER, analyze

HEADER = "timestamp,latitude,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type\n"
GOOD = "2026-11-20T10:00:00,28.6139,77.2090,215,12.5,90,12,0.9,1.2,3D\n"
GOOD2 = "2026-11-20T10:00:01,28.6140,77.2091,216,12.7,91,12,0.9,1.2,3D\n"


def assert_pipeline_is_sane(path, cfg):
    """Run everything on a file and check the invariants that must hold for ANY input."""
    ing = ingest_file(path, cfg)
    results, a = analyze(ing.telemetry, cfg, ing.summary)
    s = ing.summary
    assert s["total_records"] == s["valid_records"] + s["invalid_records"]
    assert len(ing.telemetry) == s["valid_records"] and len(ing.invalid_records) == s["invalid_records"]
    assert a.overall_status in STATUS_ORDER
    for _, r in results:
        for an in r.anomalies:
            assert -1 <= an.record_index < max(len(ing.telemetry), 1)
    json.dumps(build_report(ing, a, cfg))          # must be serialisable
    assert "GNSS INTEGRITY ASSESSMENT" in format_text_summary(a)
    return ing, results, a


HOSTILE = {
    "bom_header": "\ufeff" + HEADER + GOOD + GOOD2,
    "crlf_line_endings": (HEADER + GOOD + GOOD2).replace("\n", "\r\n"),
    "uppercase_headers": HEADER.upper() + GOOD,
    "padded_headers": " Timestamp , Latitude ,Longitude,altitude,groundspeed,course,satellites,hdop,vdop, fix_type \n" + GOOD,
    "extra_columns": HEADER.strip() + ",extra\n" + GOOD.strip() + ",zzz\n",
    "reordered_columns": "latitude,timestamp,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type\n"
                         "28.6,2026-11-20T10:00:00,77.2,215,12.5,90,12,0.9,1.2,3D\n",
    "quoted_fields": HEADER + '"2026-11-20T10:00:00","28.6139","77.2090","215","12.5","90","12","0.9","1.2","3D"\n',
    "no_trailing_newline": HEADER + GOOD.strip(),
    "blank_lines": HEADER + "\n\n" + GOOD + "\n   \n" + GOOD2,
    "only_commas": HEADER + ",,,,,,,,,\n" + GOOD,
    "single_row": HEADER + GOOD,
    "identical_rows": HEADER + GOOD * 50,
    "all_optional_missing": HEADER + "2026-11-20T10:00:00,28.6,77.2,,,,,,,\n" * 5,
    "inf_values": HEADER + "2026-11-20T10:00:00,28.6,77.2,-inf,inf,90,inf,inf,inf,3D\n" + GOOD2,
    "infinite_coordinates": HEADER + "2026-11-20T10:00:00,inf,-inf,1,1,1,1,1,1,3D\n",
    "huge_values": HEADER + "2026-11-20T10:00:00,28.6,77.2,1e308,1e308,720,1e18,1e308,1e308,3D\n" + GOOD2,
    "tiny_hdop_negative_sats": HEADER + "2026-11-20T10:00:00,28.6,77.2,1,1,1,-5,0.0000001,-1,3D\n",
    "timestamp_space_separator": HEADER + "2026-11-20 10:00:00,28.6,77.2,215,12.5,90,12,0.9,1.2,3D\n",
    "timestamp_zulu": HEADER + "2026-11-20T10:00:00Z,28.6,77.2,215,12.5,90,12,0.9,1.2,3D\n",
    "timestamp_offset": HEADER + "2026-11-20T10:00:00+05:30,28.6,77.2,215,12.5,90,12,0.9,1.2,3D\n" + GOOD2,
    "timestamp_out_of_range": HEADER + "0001-01-01T00:00:00,28.6,77.2,1,1,1,1,1,1,3D\n"
                              "9999-12-31T23:59:59,28.6,77.2,1,1,1,1,1,1,3D\n" + GOOD,
    "timestamp_garbage": HEADER + "not a date,28.6,77.2,1,1,1,1,1,1,3D\n1700000000,28.6,77.2,1,1,1,1,1,1,3D\n",
    "unicode_numbers": HEADER + "2026-11-20T10:00:00,\u0662\u0668.6,77.2,\u00bd,1,1,1,1,1,3D\n",
    "semicolon_delimited": HEADER.replace(",", ";") + GOOD.replace(",", ";"),
    "very_long_field": HEADER + "2026-11-20T10:00:00,28.6,77.2," + "9" * 10000 + ",1,1,1,1,1,3D\n",
    "header_only": HEADER,
    "whitespace_only": "   \n\t\n",
    "newline_only": "\n",
    "empty": "",
    "duplicate_header_names": "timestamp,latitude,latitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type\n" + GOOD,
    "fix_type_variants": HEADER + GOOD.replace("3D", "No Fix") + GOOD2.replace("3D", "weird"),
}


@pytest.mark.parametrize("name", list(HOSTILE))
def test_hostile_input_never_crashes_and_stays_consistent(cfg, tmp_path, name):
    path = tmp_path / "t.csv"
    path.write_text(HOSTILE[name], encoding="utf-8")
    assert_pipeline_is_sane(path, cfg)


def test_binary_garbage_does_not_crash(cfg, tmp_path):
    path = tmp_path / "t.csv"
    path.write_bytes(bytes(range(256)) * 20)
    assert_pipeline_is_sane(path, cfg)


def test_directory_instead_of_file_does_not_crash(cfg, tmp_path):
    ing = ingest_file(tmp_path, cfg)
    assert ing.summary["total_records"] == 0


def test_forgiving_formats_still_parse(cfg, tmp_path):
    """Formatting differences that should NOT lose data."""
    for name in ("bom_header", "crlf_line_endings", "uppercase_headers", "padded_headers", "extra_columns",
                 "reordered_columns", "quoted_fields", "no_trailing_newline", "blank_lines",
                 "timestamp_space_separator", "timestamp_zulu", "timestamp_offset"):
        p = tmp_path / f"{name}.csv"
        p.write_text(HOSTILE[name], encoding="utf-8")
        ing = ingest_file(p, cfg)
        assert ing.summary["valid_records"] >= 1 and ing.summary["invalid_records"] == 0, name


def test_missing_values_are_never_zero(cfg, tmp_path):
    p = tmp_path / "t.csv"
    p.write_text(HOSTILE["all_optional_missing"])
    ing, results, a = assert_pipeline_is_sane(p, cfg)
    for col in ("altitude", "groundspeed", "course", "satellites", "hdop", "vdop"):
        assert ing.telemetry[col].isna().all(), col
    kinds = {x.anomaly_type for _, r in results for x in r.anomalies}
    assert {"missing_altitude", "missing_hdop", "missing_satellite_count"} <= kinds


def test_infinite_values_do_not_produce_false_physics(cfg, tmp_path):
    p = tmp_path / "t.csv"
    p.write_text(HOSTILE["inf_values"])
    ing, results, _ = assert_pipeline_is_sane(p, cfg)
    assert ing.summary["valid_records"] == 2


# ------------------------------------------------------------------- fuzzing
def mutate(lines, rng):
    lines = list(lines)
    for _ in range(rng.randint(1, 15)):
        i = rng.randrange(1, len(lines))
        op = rng.choice(["drop_field", "add_field", "garbage", "delete", "duplicate", "swap", "truncate", "blank"])
        fields = lines[i].split(",")
        if op == "drop_field" and len(fields) > 1:
            del fields[rng.randrange(len(fields))]
            lines[i] = ",".join(fields)
        elif op == "add_field":
            lines[i] += ",extra"
        elif op == "garbage":
            fields[rng.randrange(len(fields))] = rng.choice(["", "nan", "NaN", "abc", "-1", "0", "1e999", "inf",
                                                             "99999", "2026-13-45", "--", "\u00e9", "None"])
            lines[i] = ",".join(fields)
        elif op == "delete":
            del lines[i]
            if len(lines) < 2:
                break
        elif op == "duplicate":
            lines.insert(i, lines[i])
        elif op == "swap":
            j = rng.randrange(1, len(lines))
            lines[i], lines[j] = lines[j], lines[i]
        elif op == "truncate":
            lines[i] = lines[i][: rng.randrange(len(lines[i]) + 1)]
        else:
            lines[i] = ""
    return lines


@pytest.mark.slow
@pytest.mark.parametrize("source", ["normal_gps", "mixed_anomalies"])
def test_random_mutations_never_break_the_pipeline(cfg, tmp_path, project_root, source):
    original = (project_root / "datasets" / f"{source}.csv").read_text().splitlines()
    rng = random.Random(20261121)
    for n in range(25):
        path = tmp_path / f"fuzz_{n}.csv"
        path.write_text("\n".join(mutate(original, rng)) + "\n", encoding="utf-8")
        assert_pipeline_is_sane(path, cfg)


# --------------------------------------------------------------- performance
def timed_analysis(cfg, tmp_path, rows):
    path = tmp_path / "big.csv"
    gen.write_csv(rows, path)
    start = time.perf_counter()
    ing = ingest_file(path, cfg)
    _, a = analyze(ing.telemetry, cfg, ing.summary)
    return time.perf_counter() - start, a


@pytest.mark.slow
def test_long_clean_flight_is_normal_and_fast(cfg, tmp_path):
    seconds, a = timed_analysis(cfg, tmp_path, gen.generate_normal_flight(seed=1, n=20000))
    assert a.overall_status == "NORMAL" and seconds < 30


@pytest.mark.slow
def test_worst_case_fix_flapping_scales_linearly(cfg, tmp_path):
    rows = gen.generate_normal_flight(seed=2, n=20000)
    for i, r in enumerate(rows):
        r["fix_type"] = "3D" if i % 2 else "2D"
    seconds, a = timed_analysis(cfg, tmp_path, rows)
    assert seconds < 30 and any(x == "fix_instability" for x in a.anomalies_df["anomaly_type"])


@pytest.mark.slow
def test_worst_case_satellite_flapping_scales(cfg, tmp_path):
    rows = gen.generate_normal_flight(seed=3, n=20000)
    for i, r in enumerate(rows):
        r["satellites"] = 12 if i % 2 else 4
    seconds, a = timed_analysis(cfg, tmp_path, rows)
    assert seconds < 30 and a.total_anomalies > 1000


@pytest.mark.slow
def test_no_false_alarms_on_many_clean_flights(cfg, tmp_path):
    for seed in range(15):
        _, a = timed_analysis(cfg, tmp_path, gen.generate_normal_flight(seed=seed, n=3000))
        assert a.overall_status == "NORMAL", seed
        assert all(t == "constant_satellite_count" for t in a.anomalies_df["anomaly_type"])   # informational only


# ------------------------------------------------------- loader error branches
def test_field_over_csv_limit_in_data_row_stops_parsing_but_keeps_earlier_rows(cfg, tmp_path):
    path = tmp_path / "t.csv"
    path.write_text(HEADER + GOOD + "2026-11-20T10:00:01,28.6," + "9" * 200_000 + ",1,1,1,1,1,1,3D\n" + GOOD2)
    ing, _, _ = assert_pipeline_is_sane(path, cfg)
    assert any("CSV parsing stopped" in m for m in ing.messages) and ing.summary["valid_records"] >= 1


def test_field_over_csv_limit_in_header(cfg, tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("a" * 200_000 + "\n" + GOOD)
    ing, _, a = assert_pipeline_is_sane(path, cfg)
    assert any("Header could not be read" in m for m in ing.messages) and a.overall_status == "CRITICAL"


def test_unreadable_file_is_reported(cfg, tmp_path, monkeypatch):
    import pathlib
    path = tmp_path / "t.csv"
    path.write_text(HEADER + GOOD)
    real_open = pathlib.Path.open

    def deny(self, *args, **kwargs):
        if self == path:
            raise PermissionError("denied")
        return real_open(self, *args, **kwargs)
    monkeypatch.setattr(pathlib.Path, "open", deny)
    ing = ingest_file(path, cfg)
    assert any("Cannot open file" in m for m in ing.messages) and ing.summary["total_records"] == 0
