"""Central risk assessment engine.

Turns the findings of all detectors into one integrity assessment.

Status: NORMAL, WARNING, DEGRADED or CRITICAL. There is deliberately NO 'spoofed'
status: the engine detects inconsistencies, it cannot attribute a cause.

Scoring (all values in config.yaml -> risk, uncalibrated starting values):
  1. Each anomaly gets a weight: severity weight (or a per-type override) multiplied by
     the weight of its family (kinematic, vertical, timing, signal_quality, data_validity).
  2. Anomalies from any detector within correlation_window_s of each other are grouped
     into one EVENT, because one physical fault usually trips several detectors.
  3. Event score = strongest family contribution + corroboration_factor x the other
     families' contributions. Detectors of the same family (e.g. position, speed,
     acceleration) are strongly correlated, so they are NOT added together.
  4. Total score = sum of event scores -> status via status_thresholds.
  5. No valid records at all is always CRITICAL (integrity cannot be assessed).

Findings are also classified by NATURE: suspicious navigation behaviour (kinematic or
vertical inconsistencies), degraded GNSS conditions (HDOP / satellites / fix) and invalid
or missing telemetry (timing and validation problems).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from src.detectors.acceleration_detector import detect_acceleration_anomalies
from src.detectors.altitude_detector import detect_altitude_anomalies
from src.detectors.base import (ANOMALY_COLUMNS, SEVERITY_ORDER, Anomaly,
                                DetectorResult)
from src.detectors.fix_detector import detect_fix_anomalies
from src.detectors.hdop_detector import detect_hdop_anomalies
from src.detectors.position_detector import detect_position_anomalies
from src.detectors.satellite_detector import detect_satellite_anomalies
from src.detectors.speed_detector import detect_speed_anomalies
from src.detectors.timestamp_detector import detect_timestamp_anomalies

STATUS_ORDER = ["NORMAL", "WARNING", "DEGRADED", "CRITICAL"]

DISCLAIMER = ("These results are anomaly detections, not confirmation of GPS spoofing. The tool "
              "cannot determine the cause of an inconsistency from telemetry alone.")

ALTERNATIVE_CAUSES = [
    "multipath reflections", "receiver faults or firmware resets", "power interruptions",
    "poor antenna placement or shadowing", "electrical or RF interference (intentional or not)",
    "logging, serial or parsing problems",
]

DEFAULT_FAMILIES = {"kinematic": ["position", "speed", "acceleration"], "vertical": ["altitude"],
                    "timing": ["timestamp"], "signal_quality": ["hdop", "satellites", "fix"],
                    "data_validity": ["validation"]}
DEFAULT_THRESHOLDS = {"warning": 1.5, "degraded": 5.0, "critical": 12.0}
CATEGORY_OF_FAMILY = {"kinematic": "Suspicious navigation behaviour", "vertical": "Suspicious navigation behaviour",
                      "signal_quality": "Degraded GNSS conditions", "timing": "Invalid or missing telemetry",
                      "data_validity": "Invalid or missing telemetry"}
CATEGORY_ORDER = ["Suspicious navigation behaviour", "Degraded GNSS conditions", "Invalid or missing telemetry"]

# (label, function, receives earlier results as `context`). Order matters for context users.
DETECTORS = [
    ("Position continuity", detect_position_anomalies, False),
    ("Speed", detect_speed_anomalies, False),
    ("Acceleration", detect_acceleration_anomalies, False),
    ("Timestamps", detect_timestamp_anomalies, False),
    ("HDOP", detect_hdop_anomalies, False),
    ("Satellites", detect_satellite_anomalies, True),
    ("GPS fix", detect_fix_anomalies, False),
    ("Altitude", detect_altitude_anomalies, False),
]


def run_detectors(telemetry: pd.DataFrame, config: dict) -> list[tuple[str, DetectorResult]]:
    """Run every detector in order; detectors flagged for context see earlier results."""
    context: dict[str, DetectorResult] = {}
    results = []
    for label, fn, uses_context in DETECTORS:
        res = fn(telemetry, config, context=context) if uses_context else fn(telemetry, config)
        context[res.name] = res
        results.append((label, res))
    return results


# ------------------------------------------------------------------ result types
@dataclass
class IntegrityEvent:
    event_id: str
    start_time: object
    end_time: object
    severity: str
    score: float
    families: list[str]
    detectors: list[str]
    anomaly_types: list[str]
    anomaly_count: int
    lead_explanation: str
    possible_benign_causes: str
    context_note: str
    members: list[Anomaly] = field(default_factory=list, repr=False)


@dataclass
class RiskAssessment:
    overall_status: str
    total_score: float
    thresholds: dict
    total_anomalies: int
    severity_counts: dict
    events: list[IntegrityEvent]
    detector_statuses: list[dict]
    categories: list[str]
    interpretation: str
    alternative_causes: list[str]
    disclaimer: str
    anomalies_df: pd.DataFrame


def status_from_score(score: float, thresholds: dict) -> str:
    if score >= thresholds["critical"]:
        return "CRITICAL"
    if score >= thresholds["degraded"]:
        return "DEGRADED"
    if score >= thresholds["warning"]:
        return "WARNING"
    return "NORMAL"


# ------------------------------------------------------------------- internals
def _validation_anomalies(summary: dict | None, risk_cfg: dict) -> tuple[list[Anomaly], bool]:
    """Turn ingestion/validation findings into anomalies. Returns (anomalies, no_usable_data)."""
    if not summary:
        return [], False
    def make(kind, severity, observed, expected, why):
        return Anomaly(detector="validation", anomaly_type=kind, severity=severity, timestamp=None,
                       record_index=-1, source_line=None, latitude=None, longitude=None,
                       observed=observed, expected=expected, explanation=why,
                       possible_benign_causes="corrupted or truncated log files, wrong file format, "
                                              "receiver output faults or logging/parsing problems")
    total = int(summary.get("total_records", 0))
    valid = int(summary.get("valid_records", 0))
    invalid = int(summary.get("invalid_records", 0))
    if valid == 0:
        return [make("no_usable_telemetry", "high", f"{valid} usable of {total} records",
                     "at least some valid GPS records",
                     "No valid GPS records are available, so GNSS integrity cannot be assessed.")], True
    out = []
    if invalid:
        frac = invalid / max(total, 1)
        fr = risk_cfg.get("invalid_record_fraction", {})
        severity = ("high" if frac >= float(fr.get("high", 0.10))
                    else "medium" if frac >= float(fr.get("medium", 0.01)) else "low")
        out.append(make("invalid_records", severity, f"{invalid} of {total} records invalid ({frac:.1%})",
                        "all records valid",
                        "Some records failed validation and were excluded from analysis (they are kept in the "
                        "diagnostic output)."))
    if summary.get("missing_columns"):
        out.append(make("missing_columns", "medium", ", ".join(summary["missing_columns"]),
                        "all required columns present", "Required columns are missing from the file."))
    return out, False


def _timestamp_seconds(ts) -> float | None:
    if ts is None or pd.isna(ts):
        return None
    return float(pd.Timestamp(ts).timestamp())


def _context_note(families: set[str]) -> str:
    nav = bool(families & {"kinematic", "vertical"})
    sig = "signal_quality" in families
    if nav and sig:
        return ("Signal-quality degradation accompanied this event, which is consistent with benign signal-"
                "environment causes (obstruction, multipath, interference) but does not establish a cause.")
    if nav:
        return ("No accompanying HDOP, satellite or fix degradation was detected in this event. That neither "
                "rules out receiver faults, multipath or interference nor indicates spoofing; the cause cannot "
                "be determined from this telemetry alone.")
    if sig:
        return ("Only signal-quality indicators were affected; no accompanying position, speed or altitude "
                "inconsistency was detected in this event.")
    if "timing" in families:
        return "A timing or data-availability issue; check receiver output rate, logging and serial connection."
    return "A data-validity issue; check the input file and its format."


# --------------------------------------------------------------------- the engine
def assess_integrity(detector_results: list[tuple[str, DetectorResult]], config: dict,
                     ingestion_summary: dict | None = None) -> RiskAssessment:
    """Combine detector findings into an overall integrity assessment."""
    risk = config.get("risk", {})
    sev_w = {"low": 1.0, "medium": 3.0, "high": 6.0}
    sev_w.update({k: float(v) for k, v in (risk.get("severity_weights") or {}).items()})
    type_w = {k: float(v) for k, v in (risk.get("anomaly_type_weights") or {}).items()}
    families = risk.get("families") or DEFAULT_FAMILIES
    family_of = {det: fam for fam, dets in families.items() for det in dets}
    fam_w = {fam: 1.0 for fam in families}
    fam_w.update({k: float(v) for k, v in (risk.get("family_weights") or {}).items()})
    corroboration = float(risk.get("corroboration_factor", 0.5))
    window = float(risk.get("correlation_window_s", 5.0))
    thresholds = {**DEFAULT_THRESHOLDS, **{k: float(v) for k, v in (risk.get("status_thresholds") or {}).items()}}

    labels = {res.name: label for label, res in detector_results}
    all_anoms: list[Anomaly] = [a for _, res in detector_results for a in res.anomalies]
    val_anoms, no_usable = _validation_anomalies(ingestion_summary, risk)
    if val_anoms:
        labels["validation"] = "Validation"
        all_anoms += val_anoms

    items = []
    for a in all_anoms:
        fam = family_of.get(a.detector, a.detector)
        base = type_w.get(a.anomaly_type, sev_w.get(a.severity, 1.0))
        items.append({"a": a, "detector": a.detector, "family": fam,
                      "w": base * fam_w.get(fam, 1.0), "t": _timestamp_seconds(a.timestamp)})

    # --- group into events (single-linkage in time; untimed anomalies are their own events)
    timed = sorted((i for i in items if i["t"] is not None), key=lambda i: (i["t"], i["a"].record_index))
    groups, current = [], []
    for it in timed:
        if current and it["t"] - current[-1]["t"] <= window:
            current.append(it)
        else:
            if current:
                groups.append(current)
            current = [it]
    if current:
        groups.append(current)
    groups = [[i] for i in items if i["t"] is None] + groups

    events, detector_scores, total = [], {}, 0.0
    rows = []
    for n, group in enumerate(groups, start=1):
        fam_best, det_best = {}, {}
        for it in group:
            fam_best[it["family"]] = max(fam_best.get(it["family"], 0.0), it["w"])
            det_best[it["detector"]] = max(det_best.get(it["detector"], 0.0), it["w"])
        contrib = sorted(fam_best.values(), reverse=True)
        score = contrib[0] + corroboration * sum(contrib[1:])
        total += score
        for det, w in det_best.items():
            detector_scores[det] = detector_scores.get(det, 0.0) + w
        members = sorted((it["a"] for it in group), key=lambda a: (a.record_index))
        lead = max(group, key=lambda i: (i["w"], SEVERITY_ORDER[i["a"].severity]))["a"]
        eid = f"E{n:02d}"
        type_counts: dict[str, int] = {}
        for it in group:
            type_counts[it["a"].anomaly_type] = type_counts.get(it["a"].anomaly_type, 0) + 1
        causes = list(dict.fromkeys(c.strip() for it in group
                                    for c in [it["a"].possible_benign_causes] if c))
        times = [it["a"].timestamp for it in group if it["a"].timestamp is not None and not pd.isna(it["a"].timestamp)]
        events.append(IntegrityEvent(
            event_id=eid, start_time=min(times) if times else None, end_time=max(times) if times else None,
            severity=max((it["a"].severity for it in group), key=lambda s: SEVERITY_ORDER[s]),
            score=round(score, 3), families=sorted(fam_best), detectors=sorted(det_best),
            anomaly_types=[f"{k} x{v}" if v > 1 else k for k, v in type_counts.items()],
            anomaly_count=len(group), lead_explanation=lead.explanation,
            possible_benign_causes="; ".join(causes), context_note=_context_note(set(fam_best)),
            members=members))
        for it in group:
            rows.append({**it["a"].to_dict(), "family": it["family"],
                         "weighted_score": round(it["w"], 3), "event_id": eid})

    # --- overall status and per-detector status
    status = "CRITICAL" if no_usable else status_from_score(total, thresholds)
    detector_statuses = []
    for label, res in detector_results:
        detector_statuses.append(_detector_row(res.name, label, res.anomalies, detector_scores, thresholds))
    if val_anoms:
        detector_statuses.append(_detector_row("validation", "Validation", val_anoms, detector_scores, thresholds))

    severity_counts = {s: sum(a.severity == s for a in all_anoms) for s in ("high", "medium", "low")}
    scoring = [i for i in items if i["w"] > 0]           # weight 0 = informational only
    informational = len(items) - len(scoring)
    present = {i["family"] for i in scoring}
    categories = [c for c in CATEGORY_ORDER if any(CATEGORY_OF_FAMILY.get(f) == c for f in present)]
    if not categories:
        categories = ["Normal GPS behaviour"]

    if not scoring:
        interpretation = ("No anomalies exceeded the configured thresholds, so the data looks like normal GPS "
                          "behaviour; variation inside the configured noise allowances is treated as measurement "
                          "noise and is not reported. This does not prove the signals are authentic.")
        if informational:
            interpretation += (f" {informational} informational finding(s) are listed in the report but do not "
                               "affect the status.")
    else:
        interpretation = (f"{status}: findings fall into: {'; '.join(categories)}. These are inconsistencies in the "
                          "telemetry. Alternative explanations include " + ", ".join(ALTERNATIVE_CAUSES) + ". "
                          + DISCLAIMER)

    df = pd.DataFrame(rows, columns=ANOMALY_COLUMNS + ["family", "weighted_score", "event_id"])
    return RiskAssessment(
        overall_status=status, total_score=round(total, 3), thresholds=thresholds,
        total_anomalies=len(all_anoms), severity_counts=severity_counts, events=events,
        detector_statuses=detector_statuses, categories=categories, interpretation=interpretation,
        alternative_causes=list(ALTERNATIVE_CAUSES), disclaimer=DISCLAIMER, anomalies_df=df)


def _detector_row(name, label, anomalies, detector_scores, thresholds) -> dict:
    score = detector_scores.get(name, 0.0)
    top = max(anomalies, key=lambda a: SEVERITY_ORDER[a.severity]).severity if anomalies else None
    return {"detector": name, "label": label, "status": status_from_score(score, thresholds),
            "anomaly_count": len(anomalies), "max_severity": top, "score": round(score, 3)}


def analyze(telemetry: pd.DataFrame, config: dict, ingestion_summary: dict | None = None):
    """Convenience: run all detectors and assess. Returns (detector_results, assessment)."""
    results = run_detectors(telemetry, config)
    return results, assess_integrity(results, config, ingestion_summary)
