"""Streamlit dashboard for the GNSS Integrity Monitor.

Run from the project root:   streamlit run dashboard/app.py

Works fully offline. Sections: A overview, B map, C telemetry, D anomaly report,
E dataset comparison, F export. All analysis is done by the same modules as the
command-line tool; this file only handles presentation.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:          # lets `streamlit run dashboard/app.py` find `src`
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import streamlit as st

from dashboard import visualizations as viz
from src.config_loader import ConfigError, load_config
from src.gps_preprocessor import ingest_file
from src.report_generator import build_report, events_dataframe
from src.risk_engine import analyze

DATASET_DIR = PROJECT_ROOT / "datasets"
SEVERITY_LABEL = {"high": "🔴 high", "medium": "🟠 medium", "low": "🔵 low"}

st.set_page_config(page_title="GNSS Integrity Monitor", page_icon="🛰️", layout="wide")


# ------------------------------------------------------------------ analysis
def _analyze(path: Path, profile: str):
    config = load_config(profile=profile)
    ingestion = ingest_file(path, config)
    results, assessment = analyze(ingestion.telemetry, config, ingestion.summary)
    return ingestion, results, assessment, config


@st.cache_data(show_spinner="Analysing dataset...")
def analyze_bundled(path_str: str, mtime: float, profile: str):
    """mtime is part of the cache key so edited files are re-analysed."""
    return _analyze(Path(path_str), profile)


@st.cache_data(show_spinner="Analysing uploaded file...")
def analyze_uploaded(name: str, data: bytes, profile: str):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / Path(name).name
        path.write_bytes(data)
        return _analyze(path, profile)


def bundled_files() -> list[Path]:
    return sorted(DATASET_DIR.glob("*.csv")) if DATASET_DIR.is_dir() else []


def analyze_bundled_file(path: Path, profile: str):
    return analyze_bundled(str(path), path.stat().st_mtime, profile)


# ------------------------------------------------------------------- sidebar
try:
    base_config = load_config()
except ConfigError as exc:
    st.error(f"Configuration error: {exc}")
    st.stop()

profiles = list((base_config.get("aircraft", {}).get("profiles") or {}).keys())
active = base_config.get("aircraft", {}).get("active_profile")

st.sidebar.header("Data source")
profile = st.sidebar.selectbox("Aircraft profile", profiles or ["(none)"],
                               index=profiles.index(active) if active in profiles else 0,
                               help="Aircraft-specific limits from config.yaml. Thresholds are uncalibrated.")
profile = None if profile == "(none)" else profile     # no profiles defined in config.yaml
source = st.sidebar.radio("Dataset", ["Bundled dataset", "Upload CSV"])
bundle, label = None, ""
if source == "Bundled dataset":
    files = bundled_files()
    if files:
        names = [f.name for f in files]
        choice = st.sidebar.selectbox("File", names,
                                      index=names.index("mixed_anomalies.csv") if "mixed_anomalies.csv" in names else 0)
        selected = DATASET_DIR / choice
        bundle, label = analyze_bundled_file(selected, profile), choice
    else:
        st.sidebar.warning("No CSV files in datasets/. Run: python generate_datasets.py")
else:
    upload = st.sidebar.file_uploader("GPS telemetry CSV", type=["csv"])
    if upload is not None:
        bundle, label = analyze_uploaded(upload.name, upload.getvalue(), profile), upload.name

st.sidebar.header("Display")
x_axis = st.sidebar.radio("Chart x-axis", ["timestamp", "record_index"],
                          format_func=lambda v: "Timestamp" if v == "timestamp" else "Record index")
st.sidebar.caption("Thresholds in config.yaml are uncalibrated starting values; calibrate them for your "
                   "aircraft and receiver.")

st.title("🛰️ GNSS Integrity Monitor")
st.caption("Defensive anomaly detection for UAV GNSS telemetry. Anomalies are inconsistencies in the data, "
           "never confirmed spoofing.")

if bundle is None:
    st.info("Choose a bundled dataset or upload a CSV in the sidebar to begin.")
    st.stop()

ingestion, detector_results, assessment, config = bundle
telemetry, anomalies = ingestion.telemetry, assessment.anomalies_df
synthetic = viz.is_synthetic(ingestion.origin)

if synthetic:
    st.info("**Synthetic data** - this file is a generated test dataset, not a real GNSS recording.")
else:
    st.warning("**User-supplied data** - origin not verified. It may be a real recording or a synthetic file.")

tab_a, tab_b, tab_c, tab_d, tab_e, tab_f = st.tabs(
    ["A. Overview", "B. Map", "C. Telemetry", "D. Anomaly report", "E. Dataset comparison", "F. Export"])

# --------------------------------------------------------------- A. overview
with tab_a:
    s = ingestion.summary
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Dataset", label)
    c2.metric("Total records", s["total_records"])
    c3.metric("Valid records", s["valid_records"])
    c4.metric("Invalid records", s["invalid_records"])
    c5.metric("Total anomalies", assessment.total_anomalies, help=f"grouped into {len(assessment.events)} event(s)")

    status_text = (f"Overall GNSS integrity status: **{assessment.overall_status}** "
                   f"(score {assessment.total_score:g}; {len(assessment.events)} event(s))")
    {"NORMAL": st.success, "WARNING": st.warning, "DEGRADED": st.warning, "CRITICAL": st.error}[
        assessment.overall_status](status_text)
    st.write("**Nature of findings:** " + "; ".join(assessment.categories))
    st.write(assessment.interpretation)

    st.subheader("Detector status")
    st.dataframe(pd.DataFrame(assessment.detector_statuses).rename(columns={
        "label": "Detector", "status": "Status", "anomaly_count": "Anomalies",
        "max_severity": "Max severity", "score": "Score"})[["Detector", "Status", "Anomalies", "Max severity", "Score"]],
        hide_index=True)
    with st.expander("How the status is calculated"):
        t = assessment.thresholds
        st.write(f"Each anomaly is weighted by severity and detector family. Anomalies within "
                 f"{config['risk']['correlation_window_s']:g} s are grouped into one event, and strongly correlated "
                 f"detectors are not added twice. Total score thresholds: warning >= {t['warning']:g}, "
                 f"degraded >= {t['degraded']:g}, critical >= {t['critical']:g}. All values are in `config.yaml`.")
    with st.expander("Alternative explanations to consider"):
        st.write("\n".join(f"- {c}" for c in assessment.alternative_causes))
    st.caption(assessment.disclaimer)
    st.write(f"**Data origin:** {ingestion.origin}")
    for msg in ingestion.messages:
        st.warning(msg)
    if not ingestion.invalid_records.empty:
        with st.expander(f"Invalid records kept for diagnosis ({len(ingestion.invalid_records)})"):
            st.dataframe(ingestion.invalid_records, hide_index=True)
    if not ingestion.issues.empty:
        with st.expander(f"Validation issues ({len(ingestion.issues)})"):
            st.dataframe(ingestion.issues, hide_index=True)

# -------------------------------------------------------------------- B. map
with tab_b:
    if synthetic:
        st.caption("🟥 **SYNTHETIC DATA** - not a real GNSS recording.")
    view = st.radio("Map type", ["Offline plot (Plotly)", "Folium map"], horizontal=True,
                    help="The Plotly plot works without internet. The Folium map shows the same layers; "
                         "optional base-map tiles need internet.")
    if view.startswith("Offline"):
        st.plotly_chart(viz.trajectory_figure(telemetry, anomalies, synthetic), key="trajectory")
    else:
        tiles = st.checkbox("Show online base-map tiles (needs internet)", value=False)
        fmap = viz.build_folium_map(telemetry, anomalies, synthetic, online_tiles=tiles)
        if fmap is None:
            st.info("No valid positions to display.")
        else:
            try:
                from streamlit_folium import st_folium
                st_folium(fmap, height=520, returned_objects=[], key="folium_map")
            except ImportError:
                st.components.v1.html(fmap.get_root().render(), height=540)
    st.caption("Green = start, black = end, x markers = detected anomalies (red high, orange medium, blue low).")

# ------------------------------------------------------------- C. telemetry
with tab_c:
    if telemetry.empty:
        st.info("No valid telemetry to plot.")
    else:
        cols = st.columns(2)
        for i, (column, title, unit, detectors) in enumerate(viz.TELEMETRY_SERIES):
            with cols[i % 2]:
                st.plotly_chart(viz.telemetry_figure(telemetry, anomalies, column, title, unit, detectors, x_axis),
                                key=f"tel_{column}")
        position_result = dict((r.name, r) for _, r in detector_results).get("position")
        with st.expander("Derived check: reported vs position-derived speed"):
            if position_result is not None:
                st.plotly_chart(viz.implied_vs_reported_figure(telemetry, position_result.metrics, x_axis),
                                key="implied_speed")
        st.caption("Markers show anomalies from the detector(s) relevant to each series.")

# ------------------------------------------------------------ D. anomaly report
with tab_d:
    if anomalies.empty:
        st.success("No anomalies were detected. Within the configured thresholds the data looks consistent; "
                   "this does not prove the signals are authentic.")
    else:
        f1, f2, f3 = st.columns(3)
        sev = f1.multiselect("Severity", ["high", "medium", "low"], default=["high", "medium", "low"])
        dets = sorted(anomalies["detector"].unique())
        det_sel = f2.multiselect("Detector", dets, default=dets)
        evs = sorted(anomalies["event_id"].unique())
        ev_sel = f3.multiselect("Event", evs, default=evs)
        view_df = anomalies[anomalies["severity"].isin(sev) & anomalies["detector"].isin(det_sel)
                            & anomalies["event_id"].isin(ev_sel)].copy()
        table = pd.DataFrame({
            "Timestamp": view_df["timestamp"].astype(str).replace({"NaT": "file level", "None": "file level"}),
            "Anomaly type": view_df["anomaly_type"],
            "Severity": view_df["severity"].map(SEVERITY_LABEL),
            "Observed value": view_df["observed"], "Expected behaviour": view_df["expected"],
            "Explanation": view_df["explanation"], "Possible benign causes": view_df["possible_benign_causes"],
            "Detector": view_df["detector"], "Event": view_df["event_id"]})
        st.write(f"Showing {len(table)} of {len(anomalies)} anomalies.")
        st.dataframe(table, hide_index=True)
        st.subheader("Events (correlated anomalies grouped)")
        st.dataframe(events_dataframe(assessment), hide_index=True)
        with st.expander("Context for each event"):
            for e in assessment.events:
                st.markdown(f"**{e.event_id}** ({e.severity}): {e.context_note}")
    st.caption(assessment.disclaimer)

# ------------------------------------------------------------ E. comparison
with tab_e:
    st.write("Compare bundled datasets and your own CSV files side by side.")
    names = [f.name for f in bundled_files()]
    chosen = st.multiselect("Bundled datasets", names, default=names)
    uploads = st.file_uploader("Upload additional CSV files", type=["csv"], accept_multiple_files=True,
                               key="compare_uploads")
    compared: dict[str, tuple] = {}
    for name in chosen:
        compared[name] = analyze_bundled_file(DATASET_DIR / name, profile)
    for up in uploads or []:
        compared[f"{up.name} (uploaded)"] = analyze_uploaded(up.name, up.getvalue(), profile)
    if not compared:
        st.info("Select or upload at least one dataset.")
    else:
        summary = pd.DataFrame([viz.summary_row(n, b[0], b[1], b[2]) for n, b in compared.items()])
        st.dataframe(summary, hide_index=True)
        st.plotly_chart(viz.comparison_bar_figure(summary), key="compare_bar")
        series = {c: (t, u) for c, t, u, _ in viz.TELEMETRY_SERIES}
        column = st.selectbox("Overlay telemetry series", list(series),
                              index=list(series).index("groundspeed"))
        st.plotly_chart(viz.series_comparison_figure({n: b[0].telemetry for n, b in compared.items()}, column,
                                                     series[column][0], series[column][1]), key="compare_series")

# ---------------------------------------------------------------- F. export
with tab_f:
    stem = Path(label).stem or "dataset"
    st.write("Download the results for this dataset.")
    d1, d2, d3, d4 = st.columns(4)
    d1.download_button("Anomaly report (CSV)", anomalies.to_csv(index=False), f"{stem}_anomalies.csv", "text/csv")
    d2.download_button("Anomaly report (JSON)", json.dumps(build_report(ingestion, assessment, config), indent=2),
                       f"{stem}_report.json", "application/json")
    d3.download_button("Processed telemetry (CSV)", telemetry.to_csv(index=False), f"{stem}_processed.csv", "text/csv")
    d4.download_button("Invalid records (CSV)", ingestion.invalid_records.to_csv(index=False),
                       f"{stem}_invalid_records.csv", "text/csv")
    st.caption("Reports state that anomalies are not confirmation of spoofing. Synthetic origin is recorded in the JSON.")
