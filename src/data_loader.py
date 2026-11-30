"""CSV ingestion for GPS telemetry.

Reads a CSV defensively: bad rows are recorded, never silently dropped, and
nothing is converted to a number here. Every value stays a raw string so the
validator can decide what is valid. Missing values are never replaced by zero.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DEFAULT_REQUIRED_COLUMNS = [
    "timestamp", "latitude", "longitude", "altitude", "groundspeed",
    "course", "satellites", "hdop", "vdop", "fix_type",
]


@dataclass
class LoadResult:
    """Everything learned while reading a CSV file."""
    path: Path
    dataframe: pd.DataFrame                      # raw string values + 'source_line'
    missing_columns: list[str] = field(default_factory=list)
    malformed_rows: list[dict] = field(default_factory=list)  # {source_line, raw_record, reason}
    messages: list[str] = field(default_factory=list)
    origin: str = "user-supplied (origin not verified)"


def detect_origin(path: Path) -> str:
    """Label the data source. Files inside a folder named 'datasets' are treated as synthetic.

    This is only a folder-name heuristic: it cannot prove where data came from.
    """
    if path.resolve().parent.name == "datasets":
        return "SYNTHETIC (project dataset, not a real GNSS recording)"
    return "user-supplied (origin not verified)"


def _empty_frame(columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(columns=list(columns) + ["source_line"])


def load_gps_csv(path: str | Path, required_columns: list[str] | None = None) -> LoadResult:
    """Read a GPS CSV without ever raising on bad content."""
    path = Path(path)
    required = list(required_columns or DEFAULT_REQUIRED_COLUMNS)
    result = LoadResult(path=path, dataframe=_empty_frame(required), origin=detect_origin(path)
                        if path.exists() else "unknown (file not found)")

    if not path.is_file():
        result.messages.append(f"Input file not found: {path}")
        result.missing_columns = list(required)
        return result

    try:
        fh = path.open("r", encoding="utf-8-sig", newline="", errors="replace")
    except OSError as exc:
        result.messages.append(f"Cannot open file: {exc}")
        result.missing_columns = list(required)
        return result

    records: list[dict] = []
    with fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            result.messages.append("File is empty (no header row).")
            result.missing_columns = list(required)
            return result
        except csv.Error as exc:
            result.messages.append(f"Header could not be read: {exc}")
            result.missing_columns = list(required)
            return result

        header = [h.strip().lower() for h in header]
        if len(set(header)) != len(header):
            result.messages.append("Duplicate column names found; the last occurrence wins.")
        result.missing_columns = [c for c in required if c not in header]

        while True:
            try:
                row = next(reader)
            except StopIteration:
                break
            except csv.Error as exc:
                result.messages.append(f"CSV parsing stopped at line {reader.line_num}: {exc}")
                break
            if not row or all(not cell.strip() for cell in row):
                continue  # blank line: not a record
            line_no = reader.line_num
            if len(row) != len(header):
                result.malformed_rows.append({
                    "source_line": line_no,
                    "raw_record": ",".join(row),
                    "reason": f"expected {len(header)} fields but found {len(row)}",
                })
                continue
            record = {name: value.strip() for name, value in zip(header, row)}
            record["source_line"] = line_no
            records.append(record)

    columns = list(dict.fromkeys(header)) + ["source_line"]
    result.dataframe = pd.DataFrame(records, columns=columns)
    if not records and not result.malformed_rows:
        result.messages.append("File has a header but contains no data rows.")
    return result
