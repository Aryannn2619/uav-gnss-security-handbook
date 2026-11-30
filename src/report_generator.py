"""Report generation: readable text summary, CSV and JSON exports.

Everything here is presentation of a RiskAssessment; no detection logic lives here.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.detectors.base import DetectorResult
from src.risk_engine import RiskAssessment


def _clean(value):
    """Make values JSON-safe (timestamps -> ISO text, NaN -> None)."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, float) and value != value:
        return None
    if hasattr(value, "item"):
        return _clean(value.item())
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def build_report(ingestion, assessment: RiskAssessment, config: dict | None = None) -> dict:
    """Machine-readable report (also used by the dashboard export)."""
    events = [{
        "event_id": e.event_id, "start_time": e.start_time, "end_time": e.end_time, "severity": e.severity,
        "score": e.score, "families": e.families, "detectors": e.detectors, "anomaly_types": e.anomaly_types,
        "anomaly_count": e.anomaly_count, "explanation": e.lead_explanation,
        "possible_benign_causes": e.possible_benign_causes, "context_note": e.context_note}
        for e in assessment.events]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "file": ingestion.filename, "data_origin": ingestion.origin,
        "records": {k: ingestion.summary.get(k) for k in ("total_records", "valid_records", "invalid_records")},
        "overall_status": assessment.overall_status, "total_score": assessment.total_score,
        "thresholds": assessment.thresholds, "total_anomalies": assessment.total_anomalies,
        "severity_counts": assessment.severity_counts, "categories": assessment.categories,
        "interpretation": assessment.interpretation, "alternative_causes": assessment.alternative_causes,
        "disclaimer": assessment.disclaimer, "detector_statuses": assessment.detector_statuses,
        "events": events,
        "aircraft_profile": (config or {}).get("aircraft", {}).get("active_profile"),
        "threshold_note": "Thresholds are uncalibrated starting values; calibrate for the aircraft and receiver.",
        "anomalies": assessment.anomalies_df.to_dict(orient="records"),
    }
    return _clean(report)


def events_dataframe(assessment: RiskAssessment) -> pd.DataFrame:
    cols = ["event_id", "start_time", "end_time", "severity", "score", "detectors", "anomaly_types",
            "anomaly_count", "explanation", "possible_benign_causes", "context_note"]
    rows = [{"event_id": e.event_id, "start_time": e.start_time, "end_time": e.end_time,
             "severity": e.severity, "score": e.score, "detectors": ", ".join(e.detectors),
             "anomaly_types": ", ".join(e.anomaly_types), "anomaly_count": e.anomaly_count,
             "explanation": e.lead_explanation, "possible_benign_causes": e.possible_benign_causes,
             "context_note": e.context_note} for e in assessment.events]
    return pd.DataFrame(rows, columns=cols)


def write_reports(report_dir: Path, stem: str, ingestion, assessment: RiskAssessment,
                  config: dict | None = None) -> list[Path]:
    """Write <stem>_anomalies.csv, <stem>_events.csv and <stem>_report.json."""
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    paths = [report_dir / f"{stem}_anomalies.csv", report_dir / f"{stem}_events.csv",
             report_dir / f"{stem}_report.json"]
    assessment.anomalies_df.to_csv(paths[0], index=False)
    events_dataframe(assessment).to_csv(paths[1], index=False)
    paths[2].write_text(json.dumps(build_report(ingestion, assessment, config), indent=2), encoding="utf-8")
    return paths


def format_text_summary(assessment: RiskAssessment, max_events: int = 8) -> str:
    """Readable terminal summary of the integrity assessment."""
    t = assessment.thresholds
    lines = ["", "=" * 64, "GNSS INTEGRITY ASSESSMENT", "=" * 64,
             f"Overall status : {assessment.overall_status}   (score {assessment.total_score:g}; "
             f"warning >= {t['warning']:g}, degraded >= {t['degraded']:g}, critical >= {t['critical']:g})",
             f"Anomalies      : {assessment.total_anomalies} raw anomalies grouped into "
             f"{len(assessment.events)} event(s)   "
             f"[high {assessment.severity_counts['high']}, medium {assessment.severity_counts['medium']}, "
             f"low {assessment.severity_counts['low']}]",
             f"Nature         : {'; '.join(assessment.categories)}", "", "Detector status:"]
    for d in assessment.detector_statuses:
        sev = d["max_severity"] or "-"
        lines.append(f"  {d['label']:<20} {d['status']:<9} {d['anomaly_count']:>3} anomalies  "
                     f"(max severity {sev}, score {d['score']:g})")
    ranked = sorted(assessment.events, key=lambda e: -e.score)[:max_events]
    if ranked:
        lines += ["", f"Top events by score ({len(ranked)} of {len(assessment.events)}):"]
    for e in ranked:
        when = e.start_time if e.start_time is not None else "file level"
        lines += [f"\n[{e.event_id}] {e.severity.upper()}  score {e.score:g}  at {when}",
                  f"  detectors : {', '.join(e.detectors)}",
                  f"  findings  : {', '.join(e.anomaly_types)}",
                  f"  main issue: {e.lead_explanation}",
                  f"  benign?   : possible causes include {e.possible_benign_causes}.",
                  f"  context   : {e.context_note}"]
    if len(assessment.events) > len(ranked):
        lines.append(f"\n... {len(assessment.events) - len(ranked)} more event(s) in the saved report.")
    lines += ["", assessment.interpretation if assessment.total_anomalies else assessment.interpretation,
              "", "NOTE: " + assessment.disclaimer]
    return "\n".join(lines)
