"""Synthetic GPS CSV generator for the GNSS Integrity Monitor.

All output is SYNTHETIC. These are NOT real GNSS recordings and no GNSS RF
signal is simulated or transmitted: only rows of numbers are written to CSV.
Seeds are fixed, so every run produces identical files.
"""
from __future__ import annotations

import csv
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

COLUMNS = ["timestamp", "latitude", "longitude", "altitude", "groundspeed",
           "course", "satellites", "hdop", "vdop", "fix_type"]
START_TIME = datetime(2026, 11, 20, 10, 0, 0)
START_LAT, START_LON = 28.613900, 77.209000
N_RECORDS = 300
M_PER_DEG_LAT = 111_320.0
OUT_DIR = Path(__file__).resolve().parent / "datasets"


def generate_normal_flight(seed: int = 42, n: int = N_RECORDS) -> list[dict]:
    """Smooth 1 Hz flight with gentle turns, small noise and stable satellites."""
    rng = random.Random(seed)
    lat, lon = START_LAT, START_LON
    heading, speed, alt, sats = 90.0, 14.0, 215.0, 12
    rows = []
    for i in range(n):
        heading = (heading + rng.gauss(0, 0.8)) % 360
        speed = min(max(speed + rng.gauss(0, 0.25), 10.0), 20.0)
        alt += rng.gauss(0, 0.15)
        if rng.random() < 0.03:
            sats = min(max(sats + rng.choice([-1, 1]), 10), 14)
        hdop = max(0.6, 0.9 + rng.gauss(0, 0.05) + (0.1 if sats < 11 else 0))
        # true motion
        lat += speed * math.cos(math.radians(heading)) / M_PER_DEG_LAT
        lon += speed * math.sin(math.radians(heading)) / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
        # measurement noise (about 1 m) applied to the reported values only
        rep_lat = lat + rng.gauss(0, 1.0) / M_PER_DEG_LAT
        rep_lon = lon + rng.gauss(0, 1.0) / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
        rows.append({
            "timestamp": (START_TIME + timedelta(seconds=i)).isoformat(),
            "latitude": f"{rep_lat:.6f}", "longitude": f"{rep_lon:.6f}",
            "altitude": f"{alt + rng.gauss(0, 0.4):.1f}",
            "groundspeed": f"{max(0.0, speed + rng.gauss(0, 0.15)):.1f}",
            "course": f"{heading:.0f}", "satellites": sats,
            "hdop": f"{hdop:.2f}", "vdop": f"{hdop * 1.35:.2f}", "fix_type": "3D",
        })
    return rows


def inject_position_jump(rows, at=150, north_m=600.0, east_m=400.0):
    """One sudden, persistent coordinate offset; reported speed stays normal."""
    for r in rows[at:]:
        try:
            lat = float(r["latitude"]) + north_m / M_PER_DEG_LAT
            lon = float(r["longitude"]) + east_m / (M_PER_DEG_LAT * math.cos(math.radians(lat)))
        except ValueError:
            continue  # leave already-malformed rows untouched (mixed dataset)
        r["latitude"], r["longitude"] = f"{lat:.6f}", f"{lon:.6f}"


def inject_speed_anomaly(rows, start=120, length=5, value=95.0):
    """Physically implausible reported groundspeed plus one negative value."""
    for r in rows[start:start + length]:
        r["groundspeed"] = f"{value:.1f}"
    rows[start + 40]["groundspeed"] = "-3.0"


def inject_timestamp_anomaly(rows, dup_at=60, gap=(100, 105), back_at=200):
    """Duplicate, missing (removed) and backward-moving timestamps."""
    rows[dup_at]["timestamp"] = rows[dup_at - 1]["timestamp"]
    rows[back_at]["timestamp"] = rows[back_at - 5]["timestamp"]
    del rows[gap[0]:gap[1]]  # missing records create a gap


def inject_hdop_anomaly(rows, ramp=(100, 200), peak=6.0, spike_at=250):
    """Gradual HDOP rise (with fewer satellites) and a sudden short spike."""
    span = ramp[1] - ramp[0]
    for k, r in enumerate(rows[ramp[0]:ramp[1]]):
        frac = k / span
        h = float(r["hdop"]) + frac * (peak - 0.9)
        r["hdop"], r["vdop"] = f"{h:.2f}", f"{h * 1.35:.2f}"
        r["satellites"] = max(5, int(r["satellites"]) - int(frac * 6))
    for r in rows[spike_at:spike_at + 3]:
        r["hdop"], r["vdop"] = "9.50", "12.80"


def inject_gps_dropout(rows, start=120, length=30):
    """Remove GPS records for a defined period."""
    del rows[start:start + length]


def inject_invalid_coordinates(rows, base=80):
    """Out-of-range, empty and non-numeric coordinates."""
    rows[base]["latitude"] = "95.200000"
    rows[base + 1]["longitude"] = "-200.500000"
    rows[base + 2]["latitude"] = ""
    rows[base + 3]["longitude"] = "abc"


def write_csv(rows, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def generate_all(out_dir: Path = OUT_DIR) -> list[Path]:
    """Generate every dataset (seeds fixed for reproducibility)."""
    # Injectors that delete rows come last so earlier index-based edits stay aligned.
    specs = {
        "normal_gps.csv": (1, []),
        "position_jump.csv": (2, [inject_position_jump]),
        "speed_anomaly.csv": (3, [inject_speed_anomaly]),
        "timestamp_anomaly.csv": (4, [inject_timestamp_anomaly]),
        "hdop_anomaly.csv": (5, [inject_hdop_anomaly]),
        "gps_dropout.csv": (6, [inject_gps_dropout]),
        "invalid_coordinates.csv": (7, [inject_invalid_coordinates]),
        "mixed_anomalies.csv": (8, [inject_invalid_coordinates, inject_speed_anomaly,
                                    inject_position_jump, inject_hdop_anomaly,
                                    inject_timestamp_anomaly]),
    }
    written = []
    for name, (seed, injectors) in specs.items():
        rows = generate_normal_flight(seed=seed)
        for inject in injectors:
            inject(rows)
        path = out_dir / name
        write_csv(rows, path)
        written.append(path)
    return written


if __name__ == "__main__":
    print("Generating SYNTHETIC GPS datasets (not real GNSS recordings)...")
    for p in generate_all():
        print(f"  wrote {p.relative_to(Path(__file__).resolve().parent)}")
