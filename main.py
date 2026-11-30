"""Command-line entry point for the GNSS Integrity Monitor.

Loads, validates and preprocesses a GPS CSV, runs all detectors, assesses overall
integrity and prints a readable summary. Reports are saved to data/reports/.

Usage:  python main.py --input datasets/normal_gps.csv
        python main.py --input datasets/mixed_anomalies.csv --verbose
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.config_loader import PROJECT_ROOT, ConfigError, load_config
from src.detectors.base import DetectorResult
from src.gps_preprocessor import IngestionResult, ingest_file
from src.report_generator import format_text_summary, write_reports
from src.risk_engine import analyze


def print_summary(result: IngestionResult) -> None:
    s = result.summary
    print("=" * 64)
    print("GNSS INTEGRITY MONITOR - INGESTION SUMMARY")
    print("=" * 64)
    print(f"File           : {result.filename}")
    print(f"Data origin    : {result.origin}")
    print(f"Total records  : {s['total_records']}")
    print(f"Valid records  : {s['valid_records']}")
    print(f"Invalid records: {s['invalid_records']}  (kept in diagnostics, not discarded)")
    print(f"Warnings       : {s['warning_count']}   Errors: {s['error_count']}")
    if s["missing_columns"]:
        print(f"Missing columns: {', '.join(s['missing_columns'])}")
    for msg in result.messages:
        print(f"Note           : {msg}")
    if not result.invalid_records.empty:
        print("\nInvalid records (first 10):")
        for _, row in result.invalid_records.head(10).iterrows():
            print(f"  line {int(row['source_line']):>4}: {row['validation_errors']}")
    if not result.issues.empty:
        warn = result.issues[result.issues["severity"] == "warning"]
        if not warn.empty:
            print("\nWarnings (first 10):")
            for _, row in warn.head(10).iterrows():
                print(f"  line {int(row['source_line']):>4}: {row['column']}: {row['message']}")


def print_detector_details(results: list[tuple[str, DetectorResult]], limit: int = 5) -> None:
    """--verbose: individual anomalies per detector (all are always saved to the report)."""
    print("\n" + "-" * 64 + "\nDETECTOR DETAILS (--verbose)\n" + "-" * 64)
    for label, res in results:
        print(f"{label:<22}: {res.status:<7} ({len(res.anomalies)} anomalies)")
        for a in res.anomalies[:limit]:
            print(f"   [{a.severity.upper()}] {a.anomaly_type}  line {a.source_line}  {a.timestamp}")
            print(f"      observed: {a.observed}")
        if len(res.anomalies) > limit:
            print(f"   ... {len(res.anomalies) - limit} more")


def save_outputs(result: IngestionResult, assessment, config: dict, root: Path) -> list[Path]:
    """Processed telemetry + diagnostics -> data/processed/, anomaly/event/JSON reports -> data/reports/."""
    out_dir = root / "data" / "processed"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(result.filename).stem
    files = {
        out_dir / f"{stem}_processed.csv": result.telemetry,
        out_dir / f"{stem}_invalid_records.csv": result.invalid_records,
        out_dir / f"{stem}_validation_issues.csv": result.issues,
    }
    for path, frame in files.items():
        frame.to_csv(path, index=False)
    return list(files) + write_reports(root / "data" / "reports", stem, result, assessment, config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GNSS Integrity Monitor (offline analysis)")
    parser.add_argument("--input", required=True, type=Path, help="GPS telemetry CSV file")
    parser.add_argument("--config", type=Path, default=None, help="alternative config.yaml")
    parser.add_argument("--profile", default=None, help="aircraft profile name from config.yaml")
    parser.add_argument("--no-save", action="store_true", help="do not write output files")
    parser.add_argument("--verbose", action="store_true", help="list individual anomalies per detector")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config, args.profile)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    result = ingest_file(args.input, config)
    print_summary(result)
    detector_results, assessment = analyze(result.telemetry, config, result.summary)
    if args.verbose:
        print_detector_details(detector_results)
    print(format_text_summary(assessment))
    if not args.no_save:
        print("\nSaved:")
        for path in save_outputs(result, assessment, config, PROJECT_ROOT):
            print(f"  {path.relative_to(PROJECT_ROOT)}")
    return 0 if result.summary["total_records"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
