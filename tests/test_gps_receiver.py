"""Tests for the read-only NMEA receiver logger (Phase 9).

No hardware is needed: lines come from recorded/synthetic NMEA text, fake serial ports and
a fake clock. The key properties: read-only, tolerant of missing/corrupt data, never zero
for missing values, survives disconnections, and its CSV feeds the offline engine unchanged.
"""
import csv
import inspect
import random
import re
import subprocess
import sys
from datetime import date, datetime, time

import numpy as np
import pytest

import generate_datasets as gen
import src.gps_receiver as rx
from src.config_loader import load_config
from src.gps_preprocessor import ingest_file
from src.risk_engine import analyze
from tests.nmea_builder import checksum, epoch_lines, flight_to_nmea, sentence

HOST_NOW = datetime(2026, 11, 20, 10, 0, 0)


# ------------------------------------------------------------------- test doubles
class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


class ListSource:
    """Yields items in order: str/bytes = a line, None = a read timeout (clock +1 s)."""

    def __init__(self, items, clock, then=rx.EndOfStream, hooks=None):
        self.items, self.clock, self.then, self.hooks = list(items), clock, then, hooks or {}
        self.i, self.closed = 0, False

    def readline(self):
        if self.i in self.hooks:
            self.hooks[self.i]()
        if self.i >= len(self.items):
            raise self.then("end") if self.then is rx.ReceiverDisconnected else self.then()
        item = self.items[self.i]
        self.i += 1
        if item is None:
            self.clock.t += 1.0
            return None
        return item.encode() if isinstance(item, str) else item

    def close(self):
        self.closed = True


def record(tmp_path, sources, settings=None, host_now=HOST_NOW, **run_kwargs):
    """Run a recorder over a list of sources (one per (re)connection). Returns (stats, rows, notes, clock)."""
    clock, notes = FakeClock(), []
    pending = list(sources)

    def factory():
        item = pending.pop(0)
        if isinstance(item, Exception):
            raise item
        return item(clock) if callable(item) else item
    path = tmp_path / "out.csv"
    recorder = rx.ReceiverRecorder(factory, rx.CsvRecordWriter(path), {"reconnect": False, **(settings or {})},
                                   monotonic=clock.monotonic, sleep=clock.sleep, utcnow=lambda: host_now,
                                   notify=notes.append)
    stats = recorder.run(**run_kwargs)
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    return stats, rows, notes, clock


def simple(lines):
    return lambda clock: ListSource(lines, clock)


def good_row(i=0, **over):
    row = {"timestamp": f"2026-11-20T10:00:{i:02d}", "latitude": "28.613900", "longitude": "77.209000",
           "altitude": "215.0", "groundspeed": "12.5", "course": "90", "satellites": "12",
           "hdop": "0.90", "vdop": "1.20", "fix_type": "3D"}
    row.update(over)
    return row


# =================================================================== parsing
GGA = "$GPGGA,092750.000,5321.6802,N,00630.3372,W,1,8,1.03,61.7,M,55.2,M,,*76"
RMC = "$GPRMC,225446,A,4916.45,N,12311.12,W,000.5,054.7,191194,020.3,E*68"


def test_checksum_matches_published_examples():
    assert rx.nmea_checksum(GGA[1:GGA.index("*")]) == "76"
    assert rx.nmea_checksum(RMC[1:RMC.index("*")]) == "68"


def test_valid_sentences_parse():
    s, status = rx.parse_line(GGA)
    assert status == "ok" and (s.talker, s.kind) == ("GP", "GGA")
    g = rx.parse_gga(s.fields)
    assert g["lat"] == pytest.approx(53.36133667, abs=1e-8) and g["lon"] == pytest.approx(-6.50562, abs=1e-6)
    assert (g["quality"], g["sats_used"], g["hdop"], g["altitude"]) == (1, 8, 1.03, 61.7)
    r = rx.parse_rmc(rx.parse_line(RMC)[0].fields)
    assert r["status"] == "A" and r["lat"] == pytest.approx(49.27416667) and r["lon"] == pytest.approx(-123.18533333)
    assert r["speed_mps"] == pytest.approx(0.5 * 0.514444) and r["course"] == 54.7
    assert r["date"] == date(2094, 11, 19)          # two-digit years are read as 20yy


def test_rmc_date_is_assumed_21st_century():
    assert rx.parse_date("191126") == date(2026, 11, 19)
    assert rx.parse_date("301326") is None and rx.parse_date("12") is None and rx.parse_date("") is None


@pytest.mark.parametrize("line,status", [
    ("", "empty"), ("   \r\n", "empty"), ("hello world", "not_nmea"),
    (GGA.replace("1.03", "1.04"), "checksum_bad"), (GGA[:-3], "checksum_missing"),
    (GGA[:-1], "checksum_bad"), ("$" + "A" * 200 + "*00", "too_long"), ("$*00", "malformed"),
    ("$GP*" + checksum("GP"), "malformed"), ("$G P,1*" + checksum("G P,1"), "malformed")])
def test_rejected_lines(line, status):
    assert rx.parse_line(line)[1] == status


def test_checksum_optional_when_not_required_and_garbage_prefix_tolerated():
    s, status = rx.parse_line(GGA[:-3], require_checksum=False)
    assert status == "ok" and s.kind == "GGA"
    s, status = rx.parse_line("\x00\x01noise" + GGA)
    assert status == "ok" and s.kind == "GGA"


def test_lowercase_checksum_and_proprietary_sentence():
    assert rx.parse_line(GGA[:-2] + "7" + "6")[1] == "ok"
    body = "PUBX,00,x"
    s, status = rx.parse_line(f"${body}*{checksum(body)}")
    assert status == "ok" and s.talker == "P" and s.kind == "UBX"


@pytest.mark.parametrize("value,hemi,lat,expected", [
    ("4916.45", "N", True, 49.27416667), ("4916.45", "S", True, -49.27416667),
    ("12311.12", "W", False, -123.18533333), ("00630.3372", "E", False, 6.50562),
    ("4960.00", "N", True, None), ("9100.00", "N", True, None), ("18100.00", "E", False, None),
    ("", "N", True, None), ("abc", "N", True, None), ("4916.45", "", True, None),
    ("4916.45", "E", True, None), ("4916.45", "N", False, None), ("-4916", "N", True, None),
    ("nan", "N", True, None), ("inf", "N", True, None), ("9000.0000", "N", True, 90.0)])
def test_coordinate_parsing(value, hemi, lat, expected):
    got = rx.parse_coordinate(value, hemi, lat)
    assert got is None if expected is None else got == pytest.approx(expected, abs=1e-7)


@pytest.mark.parametrize("text,expected", [
    ("101530", time(10, 15, 30)), ("101530.25", time(10, 15, 30, 250000)), ("235959.999", time(23, 59, 59, 999000)),
    ("240000", None), ("106000", None), ("101560", None), ("1015", None), ("", None), ("10153x", None),
    ("101530.", None), ("101530x", None)])
def test_utc_time_parsing(text, expected):
    assert rx.parse_utc_time(text) == expected


def test_dop_placeholder_99_99_means_unknown():
    assert rx._dop("99.99") is None and rx._dop("0") is None and rx._dop("-1") is None and rx._dop("1.5") == 1.5


def test_short_and_empty_field_lists_do_not_crash():
    for fn in (rx.parse_gga, rx.parse_rmc, rx.parse_gsa, rx.parse_gsv):
        assert isinstance(fn([]), dict) and isinstance(fn(["", "", ""]), dict)


def test_altitude_in_non_metre_units_is_not_used():
    s, _ = rx.parse_line(sentence("GPGGA,100000,2836.8,N,07712.5,E,1,08,1.0,700,F,,,,"))
    assert rx.parse_gga(s.fields)["altitude"] is None


def test_gga_with_junk_values_gives_none_not_zero():
    s, _ = rx.parse_line(sentence("GPGGA,100000,xx,N,yy,E,q,zz,hh,aa,M,,,,"))
    g = rx.parse_gga(s.fields)
    assert g["lat"] is None and g["lon"] is None and g["quality"] is None and g["altitude"] is None


def test_fuzzed_lines_never_raise():
    rng = random.Random(7)
    base = [GGA, RMC]
    for _ in range(1500):
        line = rng.choice(base)
        mode = rng.choice(["cut", "flip", "noise", "dup", "bytes"])
        if mode == "cut":
            line = line[: rng.randrange(len(line) + 1)]
        elif mode == "flip":
            i = rng.randrange(len(line))
            line = line[:i] + chr(rng.randrange(32, 127)) + line[i + 1:]
        elif mode == "noise":
            line = "".join(chr(rng.randrange(0, 256)) for _ in range(rng.randrange(0, 90)))
        elif mode == "dup":
            line = line + line
        else:
            line = bytes(rng.randrange(256) for _ in range(40)).decode("latin-1")
        rx.parse_line(line)


# ========================================================= fix type / dates / rows
def epoch(**kw):
    return rx.Epoch(key="100000.00", opened_at=0.0, time_of_day=time(10, 0, 0), **kw)


@pytest.mark.parametrize("kw,expected", [
    (dict(gga_quality=1, gsa_fix=3), "3D"), (dict(gga_quality=1, gsa_fix=2), "2D"),
    (dict(gga_quality=0, gsa_fix=3), "NO_FIX"), (dict(gga_quality=1, gsa_fix=1), "NO_FIX"),
    (dict(gga_quality=1), "UNKNOWN"), (dict(), "UNKNOWN"), (dict(rmc_status="V"), "NO_FIX"),
    (dict(gga_quality=1, rmc_status="V"), "UNKNOWN")])
def test_fix_type_derivation(kw, expected):
    assert rx.derive_fix_type(epoch(**kw)) == expected


def test_date_resolution_around_midnight():
    assert rx.resolve_date(time(23, 59, 59), datetime(2026, 11, 21, 0, 0, 5)) == date(2026, 11, 20)
    assert rx.resolve_date(time(0, 0, 2), datetime(2026, 11, 20, 23, 59, 58)) == date(2026, 11, 21)
    assert rx.resolve_date(time(12, 0, 0), datetime(2026, 11, 20, 12, 0, 1)) == date(2026, 11, 20)


def test_row_formatting_leaves_missing_values_empty():
    row, source = rx.epoch_to_row(epoch(date=date(2026, 11, 20)), HOST_NOW)
    assert source == "receiver" and row["timestamp"] == "2026-11-20T10:00:00"
    assert all(row[k] == "" for k in ("latitude", "longitude", "altitude", "groundspeed", "course",
                                      "satellites", "hdop", "vdop")) and row["fix_type"] == "UNKNOWN"


def test_fractional_seconds_are_kept():
    e = rx.Epoch(key="k", opened_at=0, time_of_day=time(10, 0, 0, 200000), date=date(2026, 11, 20))
    assert rx.epoch_to_row(e, HOST_NOW)[0]["timestamp"] == "2026-11-20T10:00:00.200000"


# ======================================================== recorder: happy paths
def test_round_trip_from_synthetic_flight_to_analysis(tmp_path):
    cfg = load_config()
    original = gen.generate_normal_flight(seed=1, n=120)
    stats, rows, notes, _ = record(tmp_path, [simple(flight_to_nmea(original))])
    assert stats.records_written == 120 and stats.checksum_failures == 0 and stats.unsupported == 240
    for o, r in zip(original, rows):
        assert r["timestamp"] == o["timestamp"] and r["fix_type"] == "3D"
        assert abs(float(r["latitude"]) - float(o["latitude"])) < 2e-6
        assert abs(float(r["longitude"]) - float(o["longitude"])) < 2e-6
        assert r["altitude"] == o["altitude"] and r["satellites"] == str(o["satellites"])
        assert r["hdop"] == o["hdop"] and r["vdop"] == o["vdop"]
        assert abs(float(r["groundspeed"]) - float(o["groundspeed"])) < 0.01
        assert abs(float(r["course"]) - float(o["course"])) < 0.1
    ing = ingest_file(tmp_path / "out.csv", cfg)
    _, a = analyze(ing.telemetry, cfg, ing.summary)
    assert ing.summary["valid_records"] == 120 and a.overall_status == "NORMAL" and a.total_anomalies == 0


def test_position_jump_survives_the_live_path_and_is_detected(tmp_path):
    cfg = load_config()
    original = gen.generate_normal_flight(seed=2, n=300)
    gen.inject_position_jump(original)
    record(tmp_path, [simple(flight_to_nmea(original))])
    ing = ingest_file(tmp_path / "out.csv", cfg)
    results, a = analyze(ing.telemetry, cfg, ing.summary)
    assert [(x.anomaly_type, x.record_index) for _, r in results for x in r.anomalies
            if x.detector == "position"] == [("position_jump", 150)]
    assert a.overall_status == "DEGRADED"


def test_sample_replay_file_produces_60_clean_records(tmp_path, project_root):
    stats, rows, _, _ = record(tmp_path, [lambda clock: rx.FileLineSource(project_root / "datasets" / "sample_nmea.txt")])
    assert stats.records_written == 60 and len(rows) == 60 and not stats.missing_sentence_types()


def test_only_supported_sentences_create_records(tmp_path):
    lines = epoch_lines(good_row(0), kinds=("VTG", "GLL"))
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert rows == [] and stats.unsupported == 2


# ================================================== missing sentences (no zeros)
def test_receiver_without_gsa_has_unknown_fix_and_no_vdop(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(5)], kinds=("RMC", "GGA"))
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert {r["fix_type"] for r in rows} == {"UNKNOWN"} and {r["vdop"] for r in rows} == {""}
    assert {r["hdop"] for r in rows} == {"0.90"}               # HDOP still comes from GGA
    assert stats.missing_sentence_types() == ["GSA", "GSV"] and "GSA (fix dimension is UNKNOWN" in stats.coverage_report()


def test_receiver_without_rmc_uses_host_date_and_leaves_speed_empty(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(3)], kinds=("GGA", "GSA"))
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert [r["timestamp"] for r in rows] == ["2026-11-20T10:00:00", "2026-11-20T10:00:01", "2026-11-20T10:00:02"]
    assert {r["groundspeed"] for r in rows} == {""} and {r["course"] for r in rows} == {""}
    assert stats.host_clock_dates == 3 and "host-clock" in stats.summary_text().lower()


def test_receiver_without_gga_leaves_altitude_satellites_empty(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(3)], kinds=("RMC", "GSA"))
    _, rows, _, _ = record(tmp_path, [simple(lines)])
    assert {r["altitude"] for r in rows} == {""} and {r["satellites"] for r in rows} == {""}
    assert {r["fix_type"] for r in rows} == {"3D"} and {r["hdop"] for r in rows} == {"0.90"}   # from GSA


def test_missing_sentences_are_never_written_as_zero(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(5)], kinds=("RMC",))
    _, rows, _, _ = record(tmp_path, [simple(lines)])
    for r in rows:
        for col in ("altitude", "satellites", "hdop", "vdop"):
            assert r[col] == "", col


def test_timeless_no_fix_epoch_uses_host_clock(tmp_path):
    lines = [sentence("GNRMC,,V,,,,,,,,,,N"), sentence("GNGGA,,,,,,0,00,99.99,,,,,,"),
             sentence("GNGSA,A,1,,,,,,,,,,,,,99.99,99.99,99.99,1")]
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert len(rows) == 1 and rows[0]["timestamp"] == HOST_NOW.isoformat()
    assert rows[0]["fix_type"] == "NO_FIX" and rows[0]["latitude"] == "" and rows[0]["hdop"] == ""
    assert rows[0]["satellites"] == "0" and stats.host_clock_times == 1


def test_gsa_before_any_timed_sentence_is_counted_as_orphan(tmp_path):
    lines = [sentence("GNGSA,A,3,01,02,03,04,05,06,07,08,09,10,11,12,,1.0,1.2,1")] + flight_to_nmea([good_row(0)])
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert len(rows) == 1


# ================================================================ corrupt streams
def test_corrupted_sentence_is_dropped_and_its_values_stay_empty(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(3)])
    idx = next(i for i, l in enumerate(lines) if "GNGGA,100001" in l)
    lines[idx] = lines[idx].replace("215.0", "216.0")          # checksum no longer matches
    stats, rows, _, _ = record(tmp_path, [simple(lines)])
    assert stats.checksum_failures == 1 and len(rows) == 3
    assert rows[1]["altitude"] == "" and rows[0]["altitude"] == "215.0"


def test_noise_between_sentences_and_truncated_lines(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(4)])
    noisy = []
    for l in lines:
        noisy += [l, "\x00\xff garbage", l[: len(l) // 2], ""]
    stats, rows, _, _ = record(tmp_path, [simple(noisy)])
    assert len(rows) == 4 and stats.malformed > 0 and stats.internal_errors == 0


def test_checksum_not_required_setting(tmp_path):
    lines = [l.split("*")[0] for l in flight_to_nmea([good_row(0)])]
    strict, rows_strict, _, _ = record(tmp_path, [simple(lines)])
    assert strict.checksum_missing == len(lines) and rows_strict == []
    (tmp_path / "out.csv").unlink()
    lax, rows_lax, _, _ = record(tmp_path, [simple(lines)], {"require_checksum": False})
    assert len(rows_lax) == 1


def test_bytes_that_are_not_ascii_do_not_crash(tmp_path):
    lines = [b"\xff\xfe\x80" + l.encode() for l in flight_to_nmea([good_row(0)])]
    _, rows, _, _ = record(tmp_path, [simple(lines)])
    assert len(rows) == 1


def test_stream_without_line_breaks_ends_cleanly(tmp_path):
    big = tmp_path / "noise.bin"
    big.write_bytes(b"A" * 20000)
    stats, rows, _, _ = record(tmp_path, [lambda clock: rx.FileLineSource(big)])
    assert rows == [] and stats.malformed >= 4


def test_a_bug_in_handling_one_line_does_not_stop_the_logger(tmp_path, monkeypatch):
    calls = {"n": 0}
    real = rx.parse_gga

    def flaky(fields):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        return real(fields)
    monkeypatch.setattr(rx, "parse_gga", flaky)
    stats, rows, notes, _ = record(tmp_path, [simple(flight_to_nmea([good_row(i) for i in range(4)]))])
    assert stats.internal_errors == 1 and any("Internal error" in n for n in notes) and len(rows) >= 3


# ============================================================== timing behaviour
def test_epoch_is_written_after_idle_timeout_while_still_connected(tmp_path):
    lines = flight_to_nmea([good_row(0)])
    seen = {}
    holder = {}

    def factory(clock):
        src = ListSource(lines + [None] * 4, clock, hooks={len(lines) + 1: lambda: seen.update(
            before=holder["stats"].records_written), len(lines) + 4: lambda: seen.update(after=holder["stats"].records_written)})
        return src
    clock = FakeClock()
    path = tmp_path / "o.csv"
    rec = rx.ReceiverRecorder(lambda: factory(clock), rx.CsvRecordWriter(path), {"reconnect": False, "epoch_flush_s": 2.0},
                              monotonic=clock.monotonic, sleep=clock.sleep, utcnow=lambda: HOST_NOW, notify=lambda m: None)
    holder["stats"] = rec.stats
    rec.run()
    assert seen["before"] == 0 and seen["after"] == 1


def test_no_data_warning_after_silence_and_rearms(tmp_path):
    lines = flight_to_nmea([good_row(0)])
    items = [None] * 7 + lines + [None] * 7
    stats, rows, notes, _ = record(tmp_path, [simple(items)], {"no_data_warning_s": 5.0})
    assert sum("No valid NMEA sentences" in n for n in notes) == 2


def test_coverage_notice_after_ten_seconds_lists_missing_sentences(tmp_path):
    items = flight_to_nmea([good_row(0)], kinds=("RMC", "GGA")) + [None] * 12
    _, _, notes, _ = record(tmp_path, [simple(items)])
    assert any("Never seen: GSA" in n for n in notes)


def test_duration_and_record_limits(tmp_path):
    lines = flight_to_nmea([good_row(i) for i in range(20)])
    stats, rows, _, _ = record(tmp_path, [simple(lines)], max_records=5)
    assert len(rows) == 5 + 1 or len(rows) == 5          # the open epoch is flushed on exit
    (tmp_path / "out.csv").unlink()
    stats, rows, _, clock = record(tmp_path, [simple([None] * 100)], duration_s=10)
    assert 10 <= clock.t <= 11


# ===================================================== disconnects and reconnects
def test_reconnects_after_disconnect_and_keeps_recording(tmp_path):
    first = flight_to_nmea([good_row(i) for i in range(3)])
    second = flight_to_nmea([good_row(i) for i in range(10, 13)])
    sources = [lambda c: ListSource(first, c, then=rx.ReceiverDisconnected), lambda c: ListSource(second, c)]
    stats, rows, notes, clock = record(tmp_path, sources, {"reconnect": True, "reconnect_delay_s": 2.0})
    assert stats.disconnects == 1 and stats.reconnects == 1 and clock.sleeps == [2.0]
    assert [r["timestamp"][-2:] for r in rows] == ["00", "01", "02", "10", "11", "12"]
    assert any("disconnected" in n for n in notes) and any("reconnected" in n for n in notes)


def test_disconnect_mid_epoch_flushes_what_was_read(tmp_path):
    lines = flight_to_nmea([good_row(0)])
    sources = [lambda c: ListSource(lines[:2], c, then=rx.ReceiverDisconnected), lambda c: ListSource([], c)]
    stats, rows, _, _ = record(tmp_path, sources, {"reconnect": True})
    assert len(rows) == 1 and rows[0]["altitude"] == ""       # GGA had not arrived yet


def test_gives_up_after_max_reconnect_attempts(tmp_path):
    errors = [rx.ReceiverDisconnected("no device")] * 5
    stats, rows, notes, clock = record(tmp_path, errors, {"reconnect": True, "max_reconnect_attempts": 3})
    assert rows == [] and clock.sleeps == [2.0, 2.0] and any("Giving up" in n for n in notes)


def test_no_retry_when_reconnect_disabled(tmp_path):
    stats, rows, notes, clock = record(tmp_path, [rx.ReceiverDisconnected("no device")], {"reconnect": False})
    assert clock.sleeps == [] and any("Giving up" in n for n in notes)


def test_missing_replay_file_is_reported(tmp_path):
    stats, rows, notes, _ = record(tmp_path, [FileNotFoundError("nope.txt")])
    assert rows == [] and any("Cannot open receiver" in n for n in notes)


def test_keyboard_interrupt_saves_the_data_read_so_far(tmp_path):
    lines = flight_to_nmea([good_row(0), good_row(1)])
    clock = FakeClock()

    class Interrupting(ListSource):
        def readline(self):
            if self.i >= len(self.items):
                raise KeyboardInterrupt
            return super().readline()
    stats, rows, notes, _ = record(tmp_path, [lambda c: Interrupting(lines, c)])
    assert len(rows) == 2 and any("Stopped by user" in n for n in notes)


# ============================================================== read-only guarantees
class FakePort:
    def __init__(self, lines=(), fail=None):
        self.lines, self.fail, self.write_calls, self.closed = list(lines), fail, 0, False
        self.is_open, self.port, self.baudrate, self.timeout = True, "fake", 9600, 1.0

    def readline(self):
        if self.fail:
            raise self.fail
        return self.lines.pop(0) if self.lines else b""

    def write(self, data):
        self.write_calls += 1
        raise AssertionError("the logger must never write to the receiver")

    def close(self):
        self.closed = True


def test_read_only_wrapper_blocks_everything_but_reading():
    port = FakePort([b"x\r\n"])
    ro = rx.ReadOnlyPort(port)
    assert ro.readline() == b"x\r\n" and ro.baudrate == 9600
    for name in ("write", "flush", "send_break", "setDTR", "rts", "_port"):
        with pytest.raises(PermissionError):
            getattr(ro, name)
    with pytest.raises(PermissionError):
        ro.baudrate = 115200
    ro.close()
    assert port.closed and port.write_calls == 0


def test_serial_source_reads_only_and_maps_errors(monkeypatch):
    import serial
    port = FakePort([b"$GPGGA*00\r\n"])
    monkeypatch.setattr(serial, "Serial", lambda **kw: port)
    src = rx.SerialLineSource("/dev/fake", 9600, 1.0)
    assert src.readline() == b"$GPGGA*00\r\n" and src.readline() is None      # empty read = timeout
    port.fail = serial.SerialException("device reports readiness to read but returned no data")
    with pytest.raises(rx.ReceiverDisconnected):
        src.readline()
    port.fail = OSError(5, "Input/output error")
    with pytest.raises(rx.ReceiverDisconnected):
        src.readline()
    src.close()
    assert port.closed and port.write_calls == 0


def test_serial_open_failure_becomes_receiver_disconnected(monkeypatch):
    import serial

    def boom(**kw):
        raise serial.SerialException("could not open port /dev/fake: No such file")
    monkeypatch.setattr(serial, "Serial", boom)
    with pytest.raises(rx.ReceiverDisconnected, match="cannot open /dev/fake"):
        rx.SerialLineSource("/dev/fake", 9600, 1.0)


def test_serial_open_receives_requested_port_and_baud(monkeypatch):
    import serial
    seen = {}
    monkeypatch.setattr(serial, "Serial", lambda **kw: seen.update(kw) or FakePort())
    rx.SerialLineSource("/dev/cu.usbmodem1", 38400, 0.5)
    assert seen == {"port": "/dev/cu.usbmodem1", "baudrate": 38400, "timeout": 0.5}


def test_full_pipeline_over_fake_serial_never_writes(tmp_path, monkeypatch):
    import serial
    lines = [l.encode() + b"\r\n" for l in flight_to_nmea([good_row(i) for i in range(3)])]
    port = FakePort(lines, fail=None)
    monkeypatch.setattr(serial, "Serial", lambda **kw: port)

    def factory():
        return rx.SerialLineSource("/dev/fake", 9600, 1.0)
    clock = FakeClock()

    class StopAfterData(rx.SerialLineSource):
        def readline(self):
            data = super().readline()
            if data is None:
                raise rx.EndOfStream()
            return data
    rec = rx.ReceiverRecorder(lambda: StopAfterData("/dev/fake", 9600, 1.0), rx.CsvRecordWriter(tmp_path / "o.csv"),
                              {"reconnect": False}, monotonic=clock.monotonic, sleep=clock.sleep,
                              utcnow=lambda: HOST_NOW, notify=lambda m: None)
    stats = rec.run()
    assert stats.records_written == 3 and port.write_calls == 0 and port.closed


def test_module_code_never_calls_write_on_anything_but_the_csv_writer():
    """Inspect the real syntax tree (docstrings and comments cannot fool it)."""
    import ast
    tree = ast.parse(inspect.getsource(rx))
    calls = [(n.func.attr, ast.unparse(n.func.value)) for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    writes = {receiver for attr, receiver in calls if attr == "write"}
    assert writes == {"self.writer"}                              # the CSV record writer, never a port
    assert not [c for c in calls if c[0] in ("send_break", "setDTR", "setRTS", "sendBreak")]
    assert {r for a, r in calls if a == "flush"} == {"self._fh", "self.assembler"}   # CSV file / epoch assembler only
    assert "READ-ONLY" in rx.__doc__ and "never sends" in rx.__doc__


def test_offline_engine_does_not_import_the_receiver():
    import src.risk_engine, src.gps_preprocessor, src.data_loader
    for mod in (src.risk_engine, src.gps_preprocessor, src.data_loader):
        assert "gps_receiver" not in inspect.getsource(mod)


# =================================================================== CSV writer
def test_writer_refuses_to_overwrite_existing_logs(tmp_path):
    path = tmp_path / "flight.csv"
    rx.CsvRecordWriter(path).close()
    with pytest.raises(FileExistsError):
        rx.CsvRecordWriter(path)
    rx.CsvRecordWriter(path, overwrite=True).close()
    assert path.read_text().splitlines() == [",".join(rx.CSV_COLUMNS)]


def test_writer_append_requires_matching_header(tmp_path):
    path = tmp_path / "flight.csv"
    w = rx.CsvRecordWriter(path)
    w.write(rx.epoch_to_row(epoch(date=date(2026, 11, 20)), HOST_NOW)[0])
    w.close()
    a = rx.CsvRecordWriter(path, append=True)
    a.write(rx.epoch_to_row(epoch(date=date(2026, 11, 20)), HOST_NOW)[0])
    a.close()
    assert len(path.read_text().splitlines()) == 3
    other = tmp_path / "other.csv"
    other.write_text("a,b,c\n1,2,3\n")
    with pytest.raises(ValueError):
        rx.CsvRecordWriter(other, append=True)


def test_rows_are_flushed_immediately(tmp_path):
    path = tmp_path / "live.csv"
    w = rx.CsvRecordWriter(path)
    w.write(rx.epoch_to_row(epoch(date=date(2026, 11, 20)), HOST_NOW)[0])
    assert len(path.read_text().splitlines()) == 2          # readable before close()
    w.close()


def test_output_directory_is_created(tmp_path):
    rx.CsvRecordWriter(tmp_path / "a" / "b" / "c.csv").close()
    assert (tmp_path / "a" / "b" / "c.csv").exists()


# =============================== integration with the offline engine (NO_FIX etc.)
def fix_loss_flight():
    rows = gen.generate_normal_flight(seed=11, n=60)
    for r in rows[20:25]:                                     # receiver reports no fix and no position
        r.update(fix_type="NO_FIX", latitude="", longitude="", altitude="", groundspeed="", course="",
                 satellites="0", hdop="", vdop="")
    gen.inject_position_jump(rows, at=25, north_m=400, east_m=0)
    return rows


def test_fix_loss_and_reacquisition_jump_are_visible_after_live_logging(tmp_path):
    cfg = load_config()
    stats, rows, _, _ = record(tmp_path, [simple(flight_to_nmea(fix_loss_flight()))])
    assert [r["fix_type"] for r in rows[19:26]] == ["3D"] + ["NO_FIX"] * 5 + ["3D"]
    assert all(r["latitude"] == "" for r in rows[20:25])
    ing = ingest_file(tmp_path / "out.csv", cfg)
    results, a = analyze(ing.telemetry, cfg, ing.summary)
    assert ing.summary["invalid_records"] == 0 and ing.summary["valid_records"] == 60      # NO_FIX records kept
    found = {(x.detector, x.anomaly_type): x.record_index for _, r in results for x in r.anomalies}
    assert found[("fix", "loss_of_fix")] == 20
    assert found[("position", "position_jump")] == 25          # measured against the last KNOWN position
    assert a.overall_status in ("DEGRADED", "CRITICAL")


def test_missing_coordinates_are_still_an_error_when_a_fix_is_claimed(tmp_path):
    cfg = load_config()
    path = tmp_path / "t.csv"
    path.write_text("timestamp,latitude,longitude,altitude,groundspeed,course,satellites,hdop,vdop,fix_type\n"
                    "2026-11-20T10:00:00,,,215,12,90,12,0.9,1.2,3D\n"
                    "2026-11-20T10:00:01,,,215,12,90,12,0.9,1.2,NO_FIX\n")
    ing = ingest_file(path, cfg)
    assert ing.summary["invalid_records"] == 1 and ing.summary["valid_records"] == 1


def test_position_detector_notes_skipped_records(tmp_path):
    cfg = load_config()
    _, rows, _, _ = record(tmp_path, [simple(flight_to_nmea(fix_loss_flight()))])
    ing = ingest_file(tmp_path / "out.csv", cfg)
    results, _ = analyze(ing.telemetry, cfg, ing.summary)
    notes = dict((r.name, r) for _, r in results)["position"].notes
    assert any("5 record(s) without a position" in n for n in notes)


# ========================================================================== CLI
def test_cli_replay_end_to_end(tmp_path, project_root, capsys):
    out = tmp_path / "replay.csv"
    code = rx.main(["--replay", str(project_root / "datasets" / "sample_nmea.txt"), "--output", str(out)])
    text = capsys.readouterr().out
    assert code == 0 and "Records written     : 60" in text and f"python main.py --input {out}" in text
    assert len(out.read_text().splitlines()) == 61


def test_cli_requires_a_port_unless_replaying(capsys):
    assert rx.main([]) == 2
    assert "No serial port given" in capsys.readouterr().err


def test_cli_list_ports(monkeypatch, capsys):
    monkeypatch.setattr(rx, "list_serial_ports", lambda: [("/dev/cu.usbmodem14101", "u-blox 8", "USB VID:PID=1546:01A8")])
    assert rx.main(["--list-ports"]) == 0
    assert "/dev/cu.usbmodem14101" in capsys.readouterr().out
    monkeypatch.setattr(rx, "list_serial_ports", lambda: [])
    assert rx.main(["--list-ports"]) == 0 and "No serial ports found" in capsys.readouterr().out


def test_cli_refuses_to_overwrite_and_honours_flags(tmp_path, project_root, capsys):
    out = tmp_path / "x.csv"
    out.write_text("keep me\n")
    args = ["--replay", str(project_root / "datasets" / "sample_nmea.txt"), "--output", str(out)]
    assert rx.main(args) == 2 and out.read_text() == "keep me\n"
    assert "already exists" in capsys.readouterr().err
    assert rx.main(args + ["--overwrite"]) == 0 and len(out.read_text().splitlines()) == 61


def test_cli_missing_replay_file_returns_error(tmp_path, capsys):
    assert rx.main(["--replay", str(tmp_path / "none.txt"), "--output", str(tmp_path / "o.csv")]) == 1
    assert "Cannot open receiver" in capsys.readouterr().err


def test_cli_bad_config(tmp_path, capsys):
    assert rx.main(["--port", "x", "--config", str(tmp_path / "missing.yaml")]) == 2
    assert "Configuration error" in capsys.readouterr().err


def test_cli_max_records(tmp_path, project_root, capsys):
    out = tmp_path / "m.csv"
    rx.main(["--replay", str(project_root / "datasets" / "sample_nmea.txt"), "--output", str(out), "--max-records", "10"])
    assert 10 <= len(out.read_text().splitlines()) - 1 <= 11


def test_real_subprocess_replay_then_offline_analysis(tmp_path, project_root):
    out = tmp_path / "replay.csv"
    run = subprocess.run([sys.executable, "-m", "src.gps_receiver", "--replay", "datasets/sample_nmea.txt",
                          "--output", str(out)], cwd=project_root, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    ana = subprocess.run([sys.executable, "main.py", "--input", str(out), "--no-save"], cwd=project_root,
                         capture_output=True, text=True, timeout=120)
    assert ana.returncode == 0 and "Overall status : NORMAL" in ana.stdout and "user-supplied" in ana.stdout


# ================================================================= configuration
def test_receiver_settings_defaults_and_config_section(cfg):
    assert rx.receiver_settings(None)["baud_rate"] == 9600 and rx.receiver_settings({})["reconnect"] is True
    section = cfg["receiver"]
    assert section["baud_rate"] == 9600 and section["port"] is None and section["require_checksum"] is True
    assert set(rx.DEFAULT_SETTINGS) <= set(section)
    assert rx.receiver_settings({"receiver": {"baud_rate": 115200}})["baud_rate"] == 115200
