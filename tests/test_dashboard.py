"""Tests for the dashboard helpers and a headless run of the Streamlit app (Phase 7)."""
from pathlib import Path

import pandas as pd
import pytest

pytest.importorskip("plotly")
pytest.importorskip("folium")

from dashboard import visualizations as viz
from src.config_loader import load_config
from src.gps_preprocessor import ingest_file
from src.risk_engine import analyze

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def config():
    return load_config()


def run(config, name):
    ing = ingest_file(ROOT / "datasets" / f"{name}.csv", config)
    results, assessment = analyze(ing.telemetry, config, ing.summary)
    return ing, results, assessment


def trace_names(fig):
    return [t.name for t in fig.data]


# ----------------------------------------------------------------- figures
def test_telemetry_figure_marks_relevant_anomalies(config):
    ing, _, a = run(config, "speed_anomaly")
    fig = viz.telemetry_figure(ing.telemetry, a.anomalies_df, "groundspeed", "Groundspeed", "m/s",
                               ("speed", "acceleration"))
    assert "Groundspeed" in trace_names(fig) and "high anomaly" in trace_names(fig)


def test_telemetry_figure_without_relevant_detector_has_no_markers(config):
    ing, _, a = run(config, "speed_anomaly")
    fig = viz.telemetry_figure(ing.telemetry, a.anomalies_df, "course", "Course", "deg", ())
    assert trace_names(fig) == ["Course"]


def test_every_series_builds_for_every_dataset_and_axis(config):
    for name in ("normal_gps", "mixed_anomalies", "gps_dropout"):
        ing, _, a = run(config, name)
        for column, title, unit, dets in viz.TELEMETRY_SERIES:
            for axis in ("timestamp", "record_index"):
                assert viz.telemetry_figure(ing.telemetry, a.anomalies_df, column, title, unit, dets, axis).data


def test_figures_survive_empty_data(config, tmp_path):
    p = tmp_path / "empty.csv"
    p.write_text("")
    ing = ingest_file(p, config)
    results, a = analyze(ing.telemetry, config, ing.summary)
    assert viz.telemetry_figure(ing.telemetry, a.anomalies_df, "altitude", "Altitude").layout.annotations
    assert viz.trajectory_figure(ing.telemetry, a.anomalies_df).layout.annotations
    assert viz.build_folium_map(ing.telemetry, a.anomalies_df) is None
    assert viz.implied_vs_reported_figure(ing.telemetry, pd.DataFrame()).layout.annotations


def test_trajectory_has_start_end_anomalies_and_synthetic_label(config):
    ing, _, a = run(config, "position_jump")
    fig = viz.trajectory_figure(ing.telemetry, a.anomalies_df, synthetic=True)
    assert {"Trajectory", "Start", "End", "high anomaly"} <= set(trace_names(fig))
    assert any(viz.SYNTHETIC_TEXT in ann.text for ann in fig.layout.annotations)
    assert fig.layout.yaxis.scaleanchor == "x" and 1.0 < fig.layout.yaxis.scaleratio < 1.3


def test_trajectory_label_absent_for_non_synthetic(config):
    ing, _, a = run(config, "normal_gps")
    fig = viz.trajectory_figure(ing.telemetry, a.anomalies_df, synthetic=False)
    assert not any(viz.SYNTHETIC_TEXT in ann.text for ann in fig.layout.annotations)


def test_implied_vs_reported_figure(config):
    ing, results, _ = run(config, "position_jump")
    metrics = dict((r.name, r) for _, r in results)["position"].metrics
    assert len(viz.implied_vs_reported_figure(ing.telemetry, metrics).data) == 2


# --------------------------------------------------------------- folium map
def test_folium_map_is_offline_by_default_and_labels_synthetic(config):
    ing, _, a = run(config, "position_jump")
    html = viz.build_folium_map(ing.telemetry, a.anomalies_df, synthetic=True).get_root().render()
    assert viz.SYNTHETIC_TEXT in html and "openstreetmap" not in html.lower()
    assert html.count("circle_marker_") >= 3          # start, end and the anomaly


def test_folium_online_tiles_are_opt_in(config):
    ing, _, a = run(config, "normal_gps")
    html = viz.build_folium_map(ing.telemetry, a.anomalies_df, online_tiles=True).get_root().render()
    assert "openstreetmap" in html.lower() and viz.SYNTHETIC_TEXT not in html


# --------------------------------------------------------------- comparison
def test_summary_row_and_comparison_figures(config):
    rows = []
    frames = {}
    for name in ("normal_gps", "position_jump", "mixed_anomalies"):
        ing, results, a = run(config, name)
        rows.append(viz.summary_row(name, ing, results, a))
        frames[name] = ing.telemetry
    df = pd.DataFrame(rows)
    assert list(df["Status"]) == ["NORMAL", "DEGRADED", "CRITICAL"]
    assert {"Position continuity", "HDOP", "Origin", "Score"} <= set(df.columns)
    assert set(df["Origin"]) == {"Synthetic"}
    bar = viz.comparison_bar_figure(df)
    assert list(bar.data[0].marker.color) == [viz.STATUS_COLORS[s] for s in df["Status"]]
    assert len(viz.series_comparison_figure(frames, "hdop", "HDOP").data) == 3


# ------------------------------------------------------------ headless app
@pytest.fixture(scope="module")
def app_test():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=120)


def test_app_runs_without_errors_and_shows_overview(app_test):
    at = app_test.run()
    assert not at.exception
    assert len(at.tabs) == 6
    labels = {m.label: m.value for m in at.metric}
    assert labels["Total records"] == "295" and labels["Invalid records"] == "4"
    assert any("CRITICAL" in e.value for e in at.error)


def test_app_switches_dataset_and_status_updates(app_test):
    at = app_test.run()
    at.sidebar.selectbox[1].set_value("normal_gps.csv").run()
    assert not at.exception and any("NORMAL" in s.value for s in at.success)
    at.sidebar.selectbox[1].set_value("position_jump.csv").run()
    assert not at.exception and any("DEGRADED" in w.value for w in at.warning)


def test_app_folium_view_and_record_index_axis(app_test):
    at = app_test.run()
    [r for r in at.radio if r.label == "Map type"][0].set_value("Folium map").run()
    assert not at.exception
    at.sidebar.radio[1].set_value("record_index").run()
    assert not at.exception


def test_app_upload_mode_without_file_shows_prompt(app_test):
    at = app_test.run()
    at.sidebar.radio[0].set_value("Upload CSV").run()
    assert not at.exception and any("upload a CSV" in i.value for i in at.info)
