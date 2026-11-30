"""Optional live GPS receiver logging (u-blox NEO-M8N or any NMEA 0183 receiver).

READ-ONLY by design
-------------------
* The serial link is wrapped in ReadOnlyPort, which refuses every call except reading and
  closing. The software never sends NMEA or UBX commands and never reconfigures the receiver.
* It does not generate, transmit or modify any GNSS signal. It only reads text that the
  receiver already outputs.

What it does
------------
Reads NMEA sentences (GGA, RMC, GSA, GSV), verifies their checksums, assembles one record
per receiver epoch and appends it to a CSV file in exactly the format the offline engine
reads. Analyse the result afterwards with:  python main.py --input <csv>

The offline analysis engine does not import this module; the two only meet through the CSV.

Design notes
------------
* A receiver does not have to send every sentence. Missing data stays EMPTY in the CSV
  (never zero) and stats.coverage_report() says which sentence types were never seen.
* GGA/RMC carry a UTC time of day; GSA/GSV carry none and belong to the epoch opened by the
  preceding timed sentence (the order u-blox receivers use).
* Date comes from RMC. Without RMC the date (and, for receivers that send no time before a
  fix, the whole timestamp) comes from the host clock; both are counted and reported.
* Serial disconnections are handled by closing the port, waiting and reopening it.

Usage
-----
  python -m src.gps_receiver --list-ports
  python -m src.gps_receiver --port /dev/cu.usbmodem14101 --baud 9600
  python -m src.gps_receiver --replay datasets/sample_nmea.txt --output data/raw/replay.csv
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
import time as _time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Callable

from src.config_loader import PROJECT_ROOT, ConfigError, load_config

CSV_COLUMNS = ["timestamp", "latitude", "longitude", "altitude", "groundspeed",
               "course", "satellites", "hdop", "vdop", "fix_type"]
SUPPORTED_SENTENCES = ("GGA", "RMC", "GSA", "GSV")
KNOTS_TO_MPS = 0.514444
BYTES_PER_LINE_LIMIT = 4096        # guards against a stream with no line breaks

DEFAULT_SETTINGS = {
    "port": None, "baud_rate": 9600, "timeout_s": 1.0, "reconnect": True, "reconnect_delay_s": 2.0,
    "max_reconnect_attempts": 30, "require_checksum": True, "max_line_length": 120,
    "epoch_flush_s": 2.0, "no_data_warning_s": 5.0, "coverage_check_s": 10.0, "output_dir": "data/raw",
}


class ReceiverDisconnected(Exception):
    """The serial device vanished or failed (unplugged, power loss, I/O error)."""


class EndOfStream(Exception):
    """A replay source reached the end of its data."""


def receiver_settings(config: dict | None) -> dict:
    """config.yaml -> receiver section merged over the defaults."""
    settings = dict(DEFAULT_SETTINGS)
    settings.update((config or {}).get("receiver") or {})
    return settings


# ===================================================================== NMEA parsing
@dataclass(frozen=True)
class Sentence:
    talker: str          # GP, GL, GA, GB, GN ... ('P' for proprietary sentences)
    kind: str            # GGA, RMC, GSA, GSV ...
    fields: list
    raw: str


def nmea_checksum(body: str) -> str:
    """XOR of every character between '$' and '*', as two upper-case hex digits."""
    value = 0
    for ch in body:
        value ^= ord(ch)
    return f"{value:02X}"


def parse_line(line: str, require_checksum: bool = True, max_length: int = 120) -> tuple:
    """Parse one text line. Returns (Sentence | None, status) where status is one of
    ok, empty, not_nmea, too_long, checksum_bad, checksum_missing, malformed."""
    text = line.strip()
    if not text:
        return None, "empty"
    start = text.rfind("$")                 # tolerate garbage before the sentence
    if start < 0:
        return None, "not_nmea"
    text = text[start:]
    if len(text) > max_length:
        return None, "too_long"
    body, star, checksum = text[1:].partition("*")
    if star:
        if len(checksum) < 2 or nmea_checksum(body) != checksum[:2].upper():
            return None, "checksum_bad"
    elif require_checksum:
        return None, "checksum_missing"
    fields = body.split(",")
    address = fields[0]
    if len(address) < 3 or not address.isalnum():
        return None, "malformed"
    if address.startswith("P"):
        talker, kind = "P", address[1:]
    else:
        talker, kind = address[:2], address[2:]
    return Sentence(talker, kind, fields[1:], text), "ok"


def _get(fields: list, index: int) -> str:
    return fields[index].strip() if index < len(fields) else ""


def _float(text: str):
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _int(text: str):
    try:
        return int(text)
    except ValueError:
        return None


def _dop(text: str):
    """Dilution of precision. Receivers print 99.99 when unknown; that and values <= 0 mean 'no value'."""
    value = _float(text)
    return value if value is not None and 0 < value < 99 else None


def parse_coordinate(value: str, hemisphere: str, is_latitude: bool):
    """ddmm.mmmm / dddmm.mmmm plus hemisphere -> signed decimal degrees (None if invalid)."""
    number = _float(value)
    hemi = hemisphere.strip().upper()
    if number is None or number < 0 or hemi not in (("N", "S") if is_latitude else ("E", "W")):
        return None
    degrees = int(number // 100)
    minutes = number - degrees * 100
    result = degrees + minutes / 60.0
    if minutes >= 60 or result > (90 if is_latitude else 180):
        return None
    return -result if hemi in ("S", "W") else result


def parse_utc_time(text: str):
    """hhmmss or hhmmss.sss -> datetime.time (None if invalid)."""
    t = text.strip()
    if len(t) < 6 or not t[:6].isdigit():
        return None
    frac = t[6:]
    if frac and not (frac.startswith(".") and frac[1:].isdigit()):
        return None
    hh, mm, ss = int(t[0:2]), int(t[2:4]), int(t[4:6])
    if hh > 23 or mm > 59 or ss > 59:
        return None
    micro = min(int(round(float("0" + frac) * 1_000_000)), 999_999) if frac else 0
    return dtime(hh, mm, ss, micro)


def parse_date(text: str):
    """ddmmyy -> date, assuming the 21st century (None if invalid)."""
    t = text.strip()
    if len(t) != 6 or not t.isdigit():
        return None
    try:
        return date(2000 + int(t[4:6]), int(t[2:4]), int(t[0:2]))
    except ValueError:
        return None


def parse_gga(fields: list) -> dict:
    units = _get(fields, 9).upper()
    return {"time_text": _get(fields, 0), "lat": parse_coordinate(_get(fields, 1), _get(fields, 2), True),
            "lon": parse_coordinate(_get(fields, 3), _get(fields, 4), False),
            "quality": _int(_get(fields, 5)), "sats_used": _int(_get(fields, 6)),
            "hdop": _dop(_get(fields, 7)),
            "altitude": _float(_get(fields, 8)) if units in ("M", "") else None}


def parse_rmc(fields: list) -> dict:
    knots = _float(_get(fields, 6))
    return {"time_text": _get(fields, 0), "status": _get(fields, 1).upper(),
            "lat": parse_coordinate(_get(fields, 2), _get(fields, 3), True),
            "lon": parse_coordinate(_get(fields, 4), _get(fields, 5), False),
            "speed_mps": None if knots is None or knots < 0 else knots * KNOTS_TO_MPS,
            "course": _float(_get(fields, 7)), "date": parse_date(_get(fields, 8))}


def parse_gsa(fields: list) -> dict:
    return {"fix_mode": _int(_get(fields, 1)), "hdop": _dop(_get(fields, 15)), "vdop": _dop(_get(fields, 16))}


def parse_gsv(fields: list) -> dict:
    return {"in_view": _int(_get(fields, 2))}


# ================================================================== epoch assembly
@dataclass
class Epoch:
    """Everything the receiver reported for one UTC time."""
    key: str | None                     # raw UTC time text, None if the receiver sent no time
    opened_at: float
    time_of_day: dtime | None = None
    date: date | None = None
    lat: float | None = None
    lon: float | None = None
    altitude: float | None = None
    speed_mps: float | None = None
    course: float | None = None
    sats_used: int | None = None
    hdop: float | None = None
    vdop: float | None = None
    gga_quality: int | None = None
    gsa_fix: int | None = None
    rmc_status: str = ""
    in_view: dict = field(default_factory=dict)       # talker -> satellites in view (GSV)
    seen: set = field(default_factory=set)


def _fill(epoch: Epoch, name: str, value) -> None:
    """Set a field only if it has no value yet (never overwrite data with nothing)."""
    if value is not None and getattr(epoch, name) is None:
        setattr(epoch, name, value)


class EpochAssembler:
    """Groups parsed sentences into epochs; completed epochs are returned by feed()/flush()."""

    def __init__(self) -> None:
        self.current: Epoch | None = None
        self.orphans = 0            # GSA/GSV received before any timed sentence

    def feed(self, sentence: Sentence, now: float) -> list:
        done = []
        kind = sentence.kind
        if kind in ("GGA", "RMC"):
            data = parse_gga(sentence.fields) if kind == "GGA" else parse_rmc(sentence.fields)
            key = data["time_text"] or None
            cur = self.current
            if cur is None or (key is not None and key != cur.key) or (cur.key is None and key is not None):
                if cur is not None:
                    done.append(cur)
                cur = self.current = Epoch(key=key, opened_at=now, time_of_day=parse_utc_time(key or ""))
            cur.seen.add(kind)
            _fill(cur, "lat", data["lat"])
            _fill(cur, "lon", data["lon"])
            if kind == "GGA":
                cur.gga_quality = data["quality"]
                _fill(cur, "sats_used", data["sats_used"])
                _fill(cur, "hdop", data["hdop"])
                _fill(cur, "altitude", data["altitude"])
            else:
                cur.rmc_status = data["status"]
                _fill(cur, "speed_mps", data["speed_mps"])
                _fill(cur, "course", data["course"])
                _fill(cur, "date", data["date"])
        elif kind in ("GSA", "GSV"):
            if self.current is None:
                self.orphans += 1
                return done
            self.current.seen.add(kind)
            if kind == "GSA":
                data = parse_gsa(sentence.fields)
                if data["fix_mode"] is not None:        # keep the worst mode if constellations disagree
                    prev = self.current.gsa_fix
                    self.current.gsa_fix = data["fix_mode"] if prev is None else min(prev, data["fix_mode"])
                _fill(self.current, "hdop", data["hdop"])
                _fill(self.current, "vdop", data["vdop"])
            else:
                view = parse_gsv(sentence.fields)["in_view"]
                if view is not None:
                    prev = self.current.in_view.get(sentence.talker, 0)
                    self.current.in_view[sentence.talker] = max(prev, view)
        return done

    def flush(self):
        epoch, self.current = self.current, None
        return epoch


def derive_fix_type(epoch: Epoch) -> str:
    """NO_FIX / 2D / 3D / UNKNOWN. GSA gives the dimension; GGA quality 0 or GSA mode 1 means no fix.

    Without GSA a valid GGA only proves a fix exists, not its dimension, so the result is UNKNOWN
    rather than a guess.
    """
    if epoch.gga_quality == 0 or epoch.gsa_fix == 1:
        return "NO_FIX"
    if epoch.gsa_fix == 2:
        return "2D"
    if epoch.gsa_fix == 3:
        return "3D"
    if epoch.gga_quality is None and epoch.rmc_status == "V":
        return "NO_FIX"
    return "UNKNOWN"


def resolve_date(time_of_day: dtime, host_now: datetime) -> date:
    """Pick the calendar date that puts time_of_day closest to the host clock (handles midnight)."""
    candidates = [host_now.date() + timedelta(days=d) for d in (-1, 0, 1)]
    return min(candidates, key=lambda d: abs((datetime.combine(d, time_of_day) - host_now).total_seconds()))


def _fmt(value, digits: int) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def epoch_to_row(epoch: Epoch, host_now: datetime) -> tuple:
    """Epoch -> (CSV row dict, time_source) where time_source is 'receiver', 'host_date' or 'host_time'."""
    if epoch.time_of_day is None:
        stamp, source = host_now, "host_time"
    elif epoch.date is not None:
        stamp, source = datetime.combine(epoch.date, epoch.time_of_day), "receiver"
    else:
        stamp, source = datetime.combine(resolve_date(epoch.time_of_day, host_now), epoch.time_of_day), "host_date"
    return {
        "timestamp": stamp.isoformat(), "latitude": _fmt(epoch.lat, 7), "longitude": _fmt(epoch.lon, 7),
        "altitude": _fmt(epoch.altitude, 1), "groundspeed": _fmt(epoch.speed_mps, 2),
        "course": _fmt(epoch.course, 1), "satellites": "" if epoch.sats_used is None else str(epoch.sats_used),
        "hdop": _fmt(epoch.hdop, 2), "vdop": _fmt(epoch.vdop, 2), "fix_type": derive_fix_type(epoch),
    }, source


# ====================================================================== line sources
class ReadOnlyPort:
    """Wraps a serial port and permits reading and closing only; any other attribute raises.

    Even the wrapped port itself is not reachable as an attribute, so a stray `port.write(...)`
    (or `port._port.write(...)`) fails with PermissionError instead of transmitting.
    """
    _ALLOWED = frozenset({"readline", "read", "close", "is_open", "in_waiting", "reset_input_buffer",
                          "port", "baudrate", "timeout"})

    def __init__(self, port) -> None:
        object.__setattr__(self, "_port", port)

    def __getattribute__(self, name: str):
        if name in ReadOnlyPort._ALLOWED:
            return getattr(object.__getattribute__(self, "_port"), name)
        if name.startswith("__") and name.endswith("__"):
            return object.__getattribute__(self, name)
        raise PermissionError(f"read-only receiver link: '{name}' is not permitted")

    def __setattr__(self, name: str, value) -> None:
        raise PermissionError("read-only receiver link: attributes cannot be changed")


class SerialLineSource:
    """Opens a serial port read-only and yields raw lines. readline() returns None on timeout."""

    def __init__(self, port: str, baud_rate: int, timeout_s: float) -> None:
        import serial                      # imported lazily so offline analysis never needs pyserial
        self._serial_module = serial
        try:
            raw = serial.Serial(port=port, baudrate=baud_rate, timeout=timeout_s)
        except (serial.SerialException, OSError, ValueError) as exc:
            raise ReceiverDisconnected(f"cannot open {port}: {exc}") from exc
        self._port = ReadOnlyPort(raw)

    def readline(self):
        try:
            data = self._port.readline()
        except (self._serial_module.SerialException, OSError) as exc:
            raise ReceiverDisconnected(str(exc)) from exc
        return data or None

    def close(self) -> None:
        try:
            self._port.close()
        except Exception:                  # closing a dead port must never raise
            pass


class FileLineSource:
    """Replays a recorded NMEA text file as if it were a live receiver."""

    def __init__(self, path: str | Path) -> None:
        self._fh = open(path, "rb")        # raises OSError if the file is missing

    def readline(self):
        data = self._fh.readline(BYTES_PER_LINE_LIMIT)
        if data == b"":
            raise EndOfStream()
        return data

    def close(self) -> None:
        self._fh.close()


def list_serial_ports() -> list:
    """[(device, description, hwid)] for the serial ports the OS can see."""
    from serial.tools import list_ports
    return [(p.device, p.description, p.hwid) for p in list_ports.comports()]


# ======================================================================= statistics
@dataclass
class ReceiverStats:
    lines: int = 0
    sentences_ok: int = 0
    checksum_failures: int = 0
    checksum_missing: int = 0
    malformed: int = 0
    unsupported: int = 0
    internal_errors: int = 0
    records_written: int = 0
    disconnects: int = 0
    reconnects: int = 0
    host_clock_dates: int = 0
    host_clock_times: int = 0
    sentence_types: Counter = field(default_factory=Counter)
    messages: list = field(default_factory=list)

    def missing_sentence_types(self) -> list:
        return [k for k in SUPPORTED_SENTENCES if self.sentence_types[k] == 0]

    def coverage_report(self) -> str:
        missing = self.missing_sentence_types()
        seen = [k for k in SUPPORTED_SENTENCES if self.sentence_types[k]]
        text = f"Sentences seen: {', '.join(seen) or 'none'}."
        effects = {"GGA": "altitude, satellite count and HDOP may be empty", "RMC": "groundspeed, course and the date come from "
                   "elsewhere or are empty", "GSA": "fix dimension is UNKNOWN and VDOP is empty",
                   "GSV": "satellites in view are not recorded"}
        if missing:
            text += " Never seen: " + "; ".join(f"{k} ({effects[k]})" for k in missing) + "."
        return text

    def summary_text(self) -> str:
        lines = [f"Lines read          : {self.lines}", f"Valid sentences     : {self.sentences_ok}",
                 f"Checksum failures   : {self.checksum_failures}   (missing checksum: {self.checksum_missing})",
                 f"Malformed/not NMEA  : {self.malformed}", f"Unsupported types   : {self.unsupported}",
                 f"Records written     : {self.records_written}",
                 f"Disconnects/reopens : {self.disconnects} / {self.reconnects}"]
        if self.host_clock_dates or self.host_clock_times:
            lines.append(f"Host-clock timing   : {self.host_clock_dates} date(s), {self.host_clock_times} full timestamp(s)")
        if self.internal_errors:
            lines.append(f"Internal errors     : {self.internal_errors} (lines skipped)")
        lines.append(self.coverage_report())
        return "\n".join(lines)


# ===================================================================== CSV writing
class CsvRecordWriter:
    """Writes records in the offline engine's CSV format, flushing after every row."""

    def __init__(self, path: str | Path, append: bool = False, overwrite: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        exists = self.path.exists() and self.path.stat().st_size > 0
        if exists and not (append or overwrite):
            raise FileExistsError(f"{self.path} already exists (use --append or --overwrite)")
        if exists and append:
            first = self.path.read_text(encoding="utf-8", errors="replace").splitlines()[0]
            if [h.strip() for h in first.split(",")] != CSV_COLUMNS:
                raise ValueError(f"{self.path} has a different header; refusing to append")
            self._fh = self.path.open("a", newline="", encoding="utf-8")
            self._writer = csv.DictWriter(self._fh, fieldnames=CSV_COLUMNS)
        else:
            self._fh = self.path.open("w", newline="", encoding="utf-8")
            self._writer = csv.DictWriter(self._fh, fieldnames=CSV_COLUMNS)
            self._writer.writeheader()
            self._fh.flush()

    def write(self, row: dict) -> None:
        self._writer.writerow(row)
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


# ======================================================================== recorder
def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ReceiverRecorder:
    """Reads lines from a source, assembles epochs and writes CSV records.

    source_factory() must return an object with readline() (bytes or None on timeout) and close(),
    raising ReceiverDisconnected on a device failure and EndOfStream when a replay ends.
    Clock and sleep functions are injectable so the behaviour can be tested without waiting.
    """

    def __init__(self, source_factory: Callable, writer, settings: dict | None = None, *,
                 monotonic: Callable = _time.monotonic, sleep: Callable = _time.sleep,
                 utcnow: Callable = _utcnow, notify: Callable | None = None) -> None:
        self.source_factory = source_factory
        self.writer = writer
        self.settings = {**DEFAULT_SETTINGS, **(settings or {})}
        self.monotonic, self.sleep, self.utcnow = monotonic, sleep, utcnow
        self.notify = notify or (lambda message: print(message, file=sys.stderr))
        self.stats = ReceiverStats()
        self.assembler = EpochAssembler()
        self._started = 0.0
        self._first_valid_at: float | None = None
        self._last_valid_at: float | None = None
        self._no_data_warned = False
        self._coverage_checked = False

    # ----------------------------------------------------------------- helpers
    def _note(self, message: str) -> None:
        self.stats.messages.append(message)
        self.notify(message)

    def _expired(self, duration_s, max_records) -> bool:
        return ((duration_s is not None and self.monotonic() - self._started >= duration_s)
                or (max_records is not None and self.stats.records_written >= max_records))

    def _emit(self, epoch: Epoch | None) -> None:
        if epoch is None:
            return
        row, source = epoch_to_row(epoch, self.utcnow())
        if source == "host_date":
            self.stats.host_clock_dates += 1
        elif source == "host_time":
            self.stats.host_clock_times += 1
        self.writer.write(row)
        self.stats.records_written += 1

    def _open_source(self, initial: bool, duration_s, max_records):
        attempts = 0
        while not self._expired(duration_s, max_records):
            try:
                return self.source_factory()
            except (ReceiverDisconnected, OSError) as exc:
                attempts += 1
                self._note(f"Cannot open receiver ({exc}); attempt {attempts}.")
                limit = int(self.settings["max_reconnect_attempts"])
                if not self.settings["reconnect"] or (limit and attempts >= limit):
                    self._note("Giving up on the receiver.")
                    return None
                self.sleep(float(self.settings["reconnect_delay_s"]))
        return None

    # --------------------------------------------------------------- line handling
    def handle_line(self, raw: bytes, now: float) -> None:
        """Process one raw line. Never raises: a bad line is counted and skipped."""
        self.stats.lines += 1
        try:
            text = raw.decode("ascii", errors="replace")
            sentence, status = parse_line(text, bool(self.settings["require_checksum"]),
                                          int(self.settings["max_line_length"]))
            if status == "checksum_bad":
                self.stats.checksum_failures += 1
            elif status == "checksum_missing":
                self.stats.checksum_missing += 1
            elif status in ("not_nmea", "too_long", "malformed"):
                self.stats.malformed += 1
            if sentence is None:
                return
            self.stats.sentences_ok += 1
            self.stats.sentence_types[sentence.kind] += 1
            self._last_valid_at = now
            self._no_data_warned = False
            if self._first_valid_at is None:
                self._first_valid_at = now
            if sentence.kind not in SUPPORTED_SENTENCES:
                self.stats.unsupported += 1
                return
            for epoch in self.assembler.feed(sentence, now):
                self._emit(epoch)
        except Exception as exc:           # a logger must keep running; the error is counted and reported
            self.stats.internal_errors += 1
            if self.stats.internal_errors == 1:
                self._note(f"Internal error while handling a line (skipped): {exc!r}")

    def _idle_checks(self, now: float) -> None:
        cur = self.assembler.current
        if cur is not None and now - cur.opened_at >= float(self.settings["epoch_flush_s"]):
            self._emit(self.assembler.flush())
        warn_after = float(self.settings["no_data_warning_s"])
        reference = self._last_valid_at if self._last_valid_at is not None else self._started
        if not self._no_data_warned and now - reference >= warn_after:
            self._no_data_warned = True
            self._note(f"No valid NMEA sentences for {now - reference:.0f} s: check the port, baud rate and cabling.")

    def _coverage_check(self, now: float) -> None:
        if (not self._coverage_checked and self._first_valid_at is not None
                and now - self._first_valid_at >= float(self.settings["coverage_check_s"])):
            self._coverage_checked = True
            if self.stats.missing_sentence_types():
                self._note("Note: " + self.stats.coverage_report())

    # -------------------------------------------------------------------- main loop
    def run(self, duration_s: float | None = None, max_records: int | None = None) -> ReceiverStats:
        """Record until the duration/record limit, the end of a replay, a give-up, or Ctrl+C."""
        self._started = self.monotonic()
        source = None
        try:
            while not self._expired(duration_s, max_records):
                if source is None:
                    source = self._open_source(self.stats.disconnects == 0, duration_s, max_records)
                    if source is None:
                        break
                    if self.stats.disconnects:
                        self.stats.reconnects += 1
                        self._note("Receiver reconnected.")
                try:
                    raw = source.readline()
                except ReceiverDisconnected as exc:
                    self.stats.disconnects += 1
                    self._note(f"Receiver disconnected ({exc}).")
                    self._emit(self.assembler.flush())
                    source.close()
                    source = None
                    if not self.settings["reconnect"]:
                        break
                    self.sleep(float(self.settings["reconnect_delay_s"]))
                    continue
                except EndOfStream:
                    break
                now = self.monotonic()
                if raw:
                    self.handle_line(raw, now)
                self._idle_checks(now)
                self._coverage_check(now)
        except KeyboardInterrupt:
            self._note("Stopped by user.")
        finally:
            self._emit(self.assembler.flush())
            if source is not None:
                source.close()
            self.writer.close()
        return self.stats


# ============================================================================ CLI
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m src.gps_receiver",
                                description="Read-only NMEA logger: receiver -> CSV for the offline analyser.")
    p.add_argument("--list-ports", action="store_true", help="show serial ports and exit")
    p.add_argument("--port", help="serial port, e.g. /dev/cu.usbmodem14101 (macOS)")
    p.add_argument("--baud", type=int, help="baud rate (default from config.yaml, 9600)")
    p.add_argument("--replay", type=Path, help="read a recorded NMEA text file instead of a serial port")
    p.add_argument("--output", type=Path, help="CSV file to write (default: data/raw/receiver_<UTC time>.csv)")
    p.add_argument("--append", action="store_true", help="append to an existing CSV")
    p.add_argument("--overwrite", action="store_true", help="replace an existing CSV")
    p.add_argument("--duration", type=float, help="stop after this many seconds")
    p.add_argument("--max-records", type=int, help="stop after this many records")
    p.add_argument("--no-reconnect", action="store_true", help="do not try to reopen the port after a disconnect")
    p.add_argument("--config", type=Path, help="alternative config.yaml")
    return p


def main(argv: list | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.list_ports:
        ports = list_serial_ports()
        if not ports:
            print("No serial ports found. Check the cable (a NEO-M8N appears as /dev/cu.usbmodem* or /dev/cu.usbserial*).")
        for device, description, hwid in ports:
            print(f"{device}  |  {description}  |  {hwid}")
        return 0
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    settings = receiver_settings(config)
    if args.baud:
        settings["baud_rate"] = args.baud
    if args.no_reconnect or args.replay:
        settings["reconnect"] = False
    port = args.port or settings["port"]
    if not args.replay and not port:
        print("No serial port given. Use --port (see --list-ports) or set receiver.port in config.yaml.", file=sys.stderr)
        return 2

    out_dir = Path(settings["output_dir"])
    out_dir = out_dir if out_dir.is_absolute() else PROJECT_ROOT / out_dir
    output = args.output or out_dir / f"receiver_{_utcnow():%Y%m%dT%H%M%S}.csv"
    try:
        writer = CsvRecordWriter(output, append=args.append, overwrite=args.overwrite)
    except (FileExistsError, ValueError, OSError) as exc:
        print(f"Cannot write output: {exc}", file=sys.stderr)
        return 2

    if args.replay:
        def factory():
            return FileLineSource(args.replay)
        print(f"Replaying {args.replay} -> {output}")
    else:
        def factory():
            return SerialLineSource(port, int(settings["baud_rate"]), float(settings["timeout_s"]))
        print(f"Recording from {port} at {settings['baud_rate']} baud -> {output}   (Ctrl+C to stop; read-only)")

    stats = ReceiverRecorder(factory, writer, settings).run(args.duration, args.max_records)
    print("\n" + stats.summary_text())
    if stats.records_written:
        print(f"\nAnalyse with:  python main.py --input {output}")
        return 0
    print("\nNo records were written.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
