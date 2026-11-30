"""Preprocessing: typed telemetry and the end-to-end ingestion pipeline.

Records are NOT sorted. Original file order is preserved because duplicate or
backward-moving timestamps are themselves anomalies for the timestamp detector.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from src.config_loader import load_config
from src.data_loader import DEFAULT_REQUIRED_COLUMNS, load_gps_csv
from src.data_validator import (normalize_fix_type, parse_numeric, parse_timestamp,
                                validate_dataframe)

NUMERIC_COLUMNS = ["latitude", "longitude", "altitude", "groundspeed",
                   "course", "satellites", "hdop", "vdop"]
OUTPUT_COLUMNS = ["record_index", "source_line", "timestamp", "dt_s"] + NUMERIC_COLUMNS + ["fix_type"]


def preprocess(valid_df: pd.DataFrame) -> pd.DataFrame:
    """Convert validated raw strings to typed columns and add timing helpers.

    Added columns:
      record_index - position in the analysed stream (0-based)
      dt_s         - seconds since the previous analysed record (NaN for the first;
                     zero or negative values reveal duplicate / backward timestamps)
    Satellites are stored as float so missing values stay NaN.
    """
    df = valid_df.reset_index(drop=True)
    out = pd.DataFrame(index=df.index)
    out["record_index"] = np.arange(len(df))
    out["source_line"] = df["source_line"].astype(float) if "source_line" in df.columns else np.nan
    if len(df) == 0:
        out["timestamp"] = pd.Series(dtype="datetime64[ns]")
    else:
        out["timestamp"] = parse_timestamp(df["timestamp"]).dt.tz_convert(None)
    out["dt_s"] = out["timestamp"].diff().dt.total_seconds()
    for col in NUMERIC_COLUMNS:
        out[col] = parse_numeric(df[col]) if col in df.columns else np.nan
    out["fix_type"] = (df["fix_type"].map(normalize_fix_type) if "fix_type" in df.columns
                       else pd.Series(["UNKNOWN"] * len(df), index=df.index))
    columns = list(OUTPUT_COLUMNS)
    if "baro_altitude" in df.columns:          # optional independent sensor column
        out["baro_altitude"] = parse_numeric(df["baro_altitude"])
        columns.append("baro_altitude")
    return out[columns]


@dataclass
class IngestionResult:
    """Output of the load -> validate -> preprocess pipeline."""
    filename: str
    path: Path
    origin: str
    telemetry: pd.DataFrame
    invalid_records: pd.DataFrame
    issues: pd.DataFrame
    messages: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def ingest_file(path: str | Path, config: dict | None = None) -> IngestionResult:
    """Run the full ingestion pipeline on one CSV file. Never raises on bad data."""
    config = config if config is not None else load_config()
    required = config.get("dataset", {}).get("required_columns", DEFAULT_REQUIRED_COLUMNS)
    loaded = load_gps_csv(path, required)
    validated = validate_dataframe(loaded.dataframe, config, loaded.malformed_rows)
    telemetry = preprocess(validated.valid_df)

    messages = list(loaded.messages)
    messages += [m for m in validated.messages if m not in messages]
    summary = validated.summary()
    summary["missing_columns"] = loaded.missing_columns
    return IngestionResult(
        filename=Path(path).name, path=Path(path), origin=loaded.origin,
        telemetry=telemetry, invalid_records=validated.invalid_df,
        issues=validated.issues_df(), messages=messages, summary=summary)
