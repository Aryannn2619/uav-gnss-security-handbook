"""Builds NMEA 0183 TEXT fixtures from CSV-style rows.

Test helper only: it produces lines of text for the parser tests and for the replay sample
(datasets/sample_nmea.txt). It does NOT generate or transmit any GNSS radio signal.

Regenerate the sample:  python -m tests.nmea_builder datasets/sample_nmea.txt
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path


def checksum(body: str) -> str:
    value = 0
    for ch in body:
        value ^= ord(ch)
    return f"{value:02X}"


def sentence(body: str) -> str:
    return f"${body}*{checksum(body)}"


def _dm(value: float, is_lat: bool) -> tuple:
    """Decimal degrees -> (ddmm.mmmmm, hemisphere)."""
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    value = abs(value)
    deg = int(value)
    minutes = (value - deg) * 60
    return (f"{deg:02d}{minutes:08.5f}" if is_lat else f"{deg:03d}{minutes:08.5f}"), hemi


def epoch_lines(row: dict, kinds=("RMC", "VTG", "GGA", "GSA", "GSV", "GLL")) -> list:
    """One receiver epoch in u-blox order. `row` uses the CSV column names (values may be empty)."""
    ts = datetime.fromisoformat(row["timestamp"]) if row.get("timestamp") else None
    hhmmss = ts.strftime("%H%M%S") + ".00" if ts else ""
    ddmmyy = ts.strftime("%d%m%y") if ts else ""
    fix = row.get("fix_type", "3D")
    has_fix = fix != "NO_FIX"
    lat = lon = ("", "")
    if row.get("latitude") not in (None, "") and row.get("longitude") not in (None, ""):
        lat, lon = _dm(float(row["latitude"]), True), _dm(float(row["longitude"]), False)
    speed = row.get("groundspeed", "")
    knots = f"{float(speed) / 0.514444:.3f}" if speed not in ("", None) else ""
    kmh = f"{float(speed) * 3.6:.3f}" if speed not in ("", None) else ""
    course = row.get("course", "")
    sats = row.get("satellites", "")
    sats_txt = f"{int(float(sats)):02d}" if sats not in ("", None) else ""
    hdop = row.get("hdop", "") or ("99.99" if not has_fix else "")
    vdop = row.get("vdop", "") or ("99.99" if not has_fix else "")
    mode = {"3D": "3", "2D": "2", "NO_FIX": "1"}.get(fix, "")
    out = []
    for kind in kinds:
        if kind == "RMC":
            out.append(sentence(f"GNRMC,{hhmmss},{'A' if has_fix else 'V'},{lat[0]},{lat[1]},{lon[0]},{lon[1]},"
                                f"{knots},{course},{ddmmyy},,,{'A' if has_fix else 'N'},V"))
        elif kind == "VTG":
            out.append(sentence(f"GNVTG,{course},T,,M,{knots},N,{kmh},K,{'A' if has_fix else 'N'}"))
        elif kind == "GGA":
            quality = "1" if has_fix else "0"
            out.append(sentence(f"GNGGA,{hhmmss},{lat[0]},{lat[1]},{lon[0]},{lon[1]},{quality},{sats_txt},{hdop},"
                                f"{row.get('altitude', '')},M,,M,,"))
        elif kind == "GSA" and mode:
            prns = ",".join(f"{i:02d}" for i in range(1, 13)) if has_fix else "," * 11
            out.append(sentence(f"GNGSA,A,{mode},{prns},{hdop and ''},{hdop},{vdop},1"))
        elif kind == "GSV":
            n = int(float(sats)) + 2 if sats not in ("", None) else 0
            out.append(sentence(f"GPGSV,1,1,{n:02d},02,45,100,40,05,30,200,38,07,60,010,42,09,15,300,35"))
        elif kind == "GLL" and lat[0]:
            out.append(sentence(f"GNGLL,{lat[0]},{lat[1]},{lon[0]},{lon[1]},{hhmmss},A,A"))
    return out


def flight_to_nmea(rows: list, **kwargs) -> list:
    lines = []
    for row in rows:
        lines += epoch_lines(row, **kwargs)
    return lines


if __name__ == "__main__":
    import generate_datasets as gen
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "datasets/sample_nmea.txt")
    target.write_text("\r\n".join(flight_to_nmea(gen.generate_normal_flight(seed=1, n=60))) + "\r\n", newline="")
    print(f"wrote {target}")
