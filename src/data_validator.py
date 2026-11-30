"""Validation of raw GPS records.

Two severities are used:
  error   - the record cannot be used for navigation analysis (bad/missing
            timestamp, latitude or longitude, or a structurally broken row). Empty
            coordinates are NOT an error when fix_type is NO_FIX (the receiver is saying it
            has no position), so loss of fix stays visible to the fix detector.
            It is removed from the analysis set but KEPT in the diagnostic output.
  warning - the record is kept for analysis, but one field is missing or
            suspicious. Out-of-range values (e.g. negative speed) are deliberately
            kept so the detectors can flag them; non-numeric values become missing.

Missing values are never replaced by zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

MISSING_TOKENS = frozenset({"", "nan", "none", "null", "n/a", "na"})

# Canonical fix types: NO_FIX, 2D, 3D, UNKNOWN
FIX_TYPE_ALIASES = {
    "3d": "3D", "3": "3D", "3d fix": "3D",
    "2d": "2D", "2": "2D", "2d fix": "2D",
    "no fix": "NO_FIX", "nofix": "NO_FIX", "no_fix": "NO_FIX", "0": "NO_FIX",
    "unknown": "UNKNOWN",
}

DEFAULT_REQUIRED = ["timestamp", "latitude", "longitude", "altitude", "groundspeed",
                    "course", "satellites", "hdop", "vdop", "fix_type"]


# ----------------------------------------------------------------- parsing helpers
def is_missing(series: pd.Series) -> pd.Series:
    """True where a value is empty/NaN/placeholder text."""
    return series.isna() | series.astype(str).str.strip().str.lower().isin(MISSING_TOKENS)


def parse_numeric(series: pd.Series) -> pd.Series:
    """Convert to float; missing or non-numeric values become NaN (never zero)."""
    cleaned = series.where(~is_missing(series), np.nan)
    return pd.to_numeric(cleaned, errors="coerce").astype(float)


def parse_timestamp(series: pd.Series) -> pd.Series:
    """Parse ISO-8601 timestamps to UTC datetimes; failures become NaT."""
    cleaned = series.where(~is_missing(series), np.nan)
    return pd.to_datetime(cleaned, errors="coerce", utc=True, format="ISO8601")


def normalize_fix_type(value) -> str:
    """Map a raw fix value to NO_FIX / 2D / 3D / UNKNOWN."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "UNKNOWN"
    return FIX_TYPE_ALIASES.get(str(value).strip().lower(), "UNKNOWN")


# ----------------------------------------------------------------------- results
@dataclass
class ValidationIssue:
    source_line: int | None
    column: str
    severity: str          # "error" or "warning"
    message: str
    value: str | None = None


@dataclass
class ValidationResult:
    valid_df: pd.DataFrame
    invalid_df: pd.DataFrame
    issues: list[ValidationIssue] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)   # file/column-level messages
    total_records: int = 0

    def issues_df(self) -> pd.DataFrame:
        cols = ["source_line", "column", "severity", "message", "value"]
        if not self.issues:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame([vars(i) for i in self.issues], columns=cols)

    def summary(self) -> dict:
        return {
            "total_records": self.total_records,
            "valid_records": len(self.valid_df),
            "invalid_records": len(self.invalid_df),
            "error_count": sum(i.severity == "error" for i in self.issues),
            "warning_count": sum(i.severity == "warning" for i in self.issues),
        }


# --------------------------------------------------------------------- validator
def validate_dataframe(df: pd.DataFrame, config: dict,
                       malformed_rows: list[dict] | None = None) -> ValidationResult:
    """Validate raw records and split them into valid and invalid sets."""
    malformed_rows = malformed_rows or []
    val_cfg = config.get("validation", {})
    lat_lo, lat_hi = val_cfg.get("latitude_range", [-90.0, 90.0])
    lon_lo, lon_hi = val_cfg.get("longitude_range", [-180.0, 180.0])
    required = config.get("dataset", {}).get("required_columns", DEFAULT_REQUIRED)

    df = df.copy().reset_index(drop=True)
    if "source_line" not in df.columns:
        df["source_line"] = np.arange(2, len(df) + 2)

    messages: list[str] = []
    issues: list[ValidationIssue] = []
    fatal: dict[int, list[str]] = {}

    absent = [c for c in required if c not in df.columns]
    for col in absent:
        messages.append(f"Required column '{col}' is missing from the file.")
        df[col] = np.nan  # kept as missing (NaN), never zero
    if len(df) == 0 and not malformed_rows:
        messages.append("No data records to validate.")

    def flag(mask: pd.Series, column: str, severity: str, text: str) -> None:
        """Record an issue for every row where mask is True."""
        for i in df.index[mask.fillna(False).to_numpy(dtype=bool)]:
            if severity == "error":
                fatal.setdefault(int(i), []).append(f"{column}: {text}")
            if column in absent:
                continue  # the column-level message already covers this
            raw = df.at[i, column]
            issues.append(ValidationIssue(
                int(df.at[i, "source_line"]), column, severity, text,
                None if pd.isna(raw) else str(raw)))

    # --- timestamp (error)
    miss = is_missing(df["timestamp"])
    ts = parse_timestamp(df["timestamp"])
    flag(miss, "timestamp", "error", "timestamp is missing")
    flag(~miss & ts.isna(), "timestamp", "error", "timestamp cannot be parsed (expected ISO-8601)")

    # --- latitude / longitude (error; but empty coordinates during a reported NO_FIX are expected)
    no_fix = df["fix_type"].astype(str).str.strip().str.lower().map(FIX_TYPE_ALIASES).eq("NO_FIX")
    for col, lo, hi in (("latitude", lat_lo, lat_hi), ("longitude", lon_lo, lon_hi)):
        miss = is_missing(df[col])
        num = parse_numeric(df[col])
        flag(miss & ~no_fix, col, "error", f"{col} is missing")
        flag(miss & no_fix, col, "warning", f"{col} unavailable while the receiver reports no fix (record kept)")
        flag(~miss & num.isna(), col, "error", f"{col} is not numeric")
        bad_range = num.notna() & (~np.isfinite(num) | (num < lo) | (num > hi))
        flag(bad_range, col, "error", f"{col} outside valid range [{lo}, {hi}]")

    # --- optional numeric fields (warning)
    def check_numeric(col: str, extra=None) -> None:
        miss = is_missing(df[col])
        num = parse_numeric(df[col])
        flag(miss, col, "warning", f"{col} value missing")
        flag(~miss & num.isna(), col, "warning", f"{col} is not numeric (treated as missing)")
        if extra:
            for mask_fn, text in extra:
                flag(num.notna() & mask_fn(num), col, "warning", text)

    check_numeric("altitude", [(lambda n: ~np.isfinite(n), "altitude is not finite")])
    check_numeric("groundspeed", [(lambda n: n < 0, "negative groundspeed (kept for the speed detector)")])
    check_numeric("course", [(lambda n: (n < 0) | (n > 360), "course outside 0-360 degrees")])
    check_numeric("satellites", [(lambda n: n < 0, "negative satellite count"),
                                 (lambda n: (n >= 0) & (n % 1 != 0), "satellite count is not a whole number")])
    check_numeric("hdop", [(lambda n: n <= 0, "HDOP must be positive")])
    check_numeric("vdop", [(lambda n: n <= 0, "VDOP must be positive")])

    # --- optional barometric altitude column (warning only when present but non-numeric)
    if "baro_altitude" in df.columns:
        miss = is_missing(df["baro_altitude"])
        flag(~miss & parse_numeric(df["baro_altitude"]).isna(), "baro_altitude", "warning",
             "baro_altitude is not numeric (treated as missing)")

    # --- fix type (warning)
    miss = is_missing(df["fix_type"])
    norm = df["fix_type"].astype(str).str.strip().str.lower().map(FIX_TYPE_ALIASES)
    flag(miss, "fix_type", "warning", "fix_type missing (treated as UNKNOWN)")
    flag(~miss & norm.isna(), "fix_type", "warning", "fix_type not recognised (treated as UNKNOWN)")

    # --- split valid / invalid
    bad_idx = sorted(fatal)
    invalid_df = df.loc[bad_idx].copy()
    invalid_df["validation_errors"] = ["; ".join(fatal[i]) for i in bad_idx]
    raw_cols = [c for c in df.columns if c != "source_line"]
    invalid_df["raw_record"] = [",".join("" if pd.isna(v) else str(v) for v in row)
                                for row in invalid_df[raw_cols].itertuples(index=False, name=None)]
    valid_df = df.drop(index=bad_idx).reset_index(drop=True)

    # structurally malformed rows (wrong field count) are also preserved
    if malformed_rows:
        extra = pd.DataFrame(malformed_rows)
        extra["validation_errors"] = "malformed row: " + extra["reason"]
        invalid_df = pd.concat([invalid_df, extra.drop(columns=["reason"])], ignore_index=True)
        for row in malformed_rows:
            issues.append(ValidationIssue(row["source_line"], "(row)", "error",
                                          f"malformed row: {row['reason']}", row["raw_record"]))

    invalid_df = invalid_df.sort_values("source_line").reset_index(drop=True)
    issues.sort(key=lambda i: (i.source_line if i.source_line is not None else -1))
    return ValidationResult(valid_df, invalid_df, issues, messages,
                            total_records=len(df) + len(malformed_rows))
