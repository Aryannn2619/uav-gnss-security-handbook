"""Plotting and map helpers for the dashboard.

Nothing here imports Streamlit, so every function can be unit-tested. All plots use
Plotly, which ships its JavaScript with the Python package and therefore works offline.
The optional Folium map only needs the internet if online base-map tiles are requested.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import plotly.graph_objects as go

SEVERITY_COLORS = {"high": "#d62728", "medium": "#ff7f0e", "low": "#1f77b4"}
STATUS_COLORS = {"NORMAL": "#2ca02c", "WARNING": "#e6b800", "DEGRADED": "#ff7f0e", "CRITICAL": "#d62728"}
SYNTHETIC_TEXT = "SYNTHETIC DATA - not a real GNSS recording"

# (column, title, unit, detectors whose anomalies are drawn on that chart)
TELEMETRY_SERIES = [
    ("latitude", "Latitude", "deg", ("position",)),
    ("longitude", "Longitude", "deg", ("position",)),
    ("altitude", "Altitude", "m", ("altitude",)),
    ("groundspeed", "Groundspeed", "m/s", ("speed", "acceleration")),
    ("course", "Course", "deg", ()),
    ("satellites", "Satellite count", "", ("satellites",)),
    ("hdop", "HDOP", "", ("hdop",)),
    ("vdop", "VDOP", "", ("hdop",)),
]


def is_synthetic(origin: str) -> bool:
    return str(origin).upper().startswith("SYNTHETIC")


def _x(telemetry: pd.DataFrame, x_axis: str) -> pd.Series:
    if x_axis == "timestamp" and "timestamp" in telemetry:
        return telemetry["timestamp"]
    return telemetry["record_index"] if "record_index" in telemetry else pd.Series(np.arange(len(telemetry)))


def _base_layout(fig: go.Figure, title: str, height: int = 280) -> go.Figure:
    fig.update_layout(title=dict(text=title, font=dict(size=14)), height=height,
                      margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.25),
                      hovermode="closest")
    return fig


def anomaly_points(telemetry: pd.DataFrame, anomalies_df: pd.DataFrame, column: str,
                   detectors, x_axis: str = "timestamp") -> pd.DataFrame:
    """Anomalies of the given detectors positioned on a telemetry series (x, y, severity, text)."""
    empty = pd.DataFrame(columns=["x", "y", "severity", "text"])
    if telemetry.empty or anomalies_df.empty or not detectors or column not in telemetry:
        return empty
    sel = anomalies_df[anomalies_df["detector"].isin(list(detectors))]
    lookup = telemetry.set_index("record_index")
    sel = sel[sel["record_index"].isin(lookup.index)]
    if sel.empty:
        return empty
    rows = lookup.loc[sel["record_index"].to_numpy()]
    x = rows["timestamp"].to_numpy() if x_axis == "timestamp" else sel["record_index"].to_numpy()
    out = pd.DataFrame({"x": x, "y": rows[column].to_numpy(), "severity": sel["severity"].to_numpy(),
                        "text": (sel["anomaly_type"] + ": " + sel["observed"].astype(str)).to_numpy()})
    return out.dropna(subset=["y"])


def _add_anomaly_markers(fig, points: pd.DataFrame) -> None:
    for severity in ("low", "medium", "high"):
        sub = points[points["severity"] == severity]
        if sub.empty:
            continue
        fig.add_trace(go.Scatter(x=sub["x"], y=sub["y"], mode="markers", name=f"{severity} anomaly",
                                 text=sub["text"], hovertemplate="%{text}<extra></extra>",
                                 marker=dict(size=10, color=SEVERITY_COLORS[severity], symbol="x",
                                             line=dict(width=1, color="black"))))


def telemetry_figure(telemetry: pd.DataFrame, anomalies_df: pd.DataFrame, column: str, title: str,
                     unit: str = "", detectors=(), x_axis: str = "timestamp") -> go.Figure:
    """One telemetry series with the relevant anomalies overlaid."""
    fig = go.Figure()
    label = f"{title} ({unit})" if unit else title
    y = telemetry[column] if column in telemetry else pd.Series(dtype=float)
    if telemetry.empty or y.isna().all():
        fig.add_annotation(text="No data", showarrow=False, font=dict(size=16, color="gray"))
    else:
        trace = go.Scattergl if len(telemetry) > 5000 else go.Scatter
        fig.add_trace(trace(x=_x(telemetry, x_axis), y=y, mode="lines", name=title, line=dict(width=1.5)))
        _add_anomaly_markers(fig, anomaly_points(telemetry, anomalies_df, column, detectors, x_axis))
    fig.update_yaxes(title_text=unit or None)
    fig.update_xaxes(title_text="Timestamp" if x_axis == "timestamp" else "Record index")
    return _base_layout(fig, label)


def implied_vs_reported_figure(telemetry: pd.DataFrame, position_metrics: pd.DataFrame,
                               x_axis: str = "timestamp") -> go.Figure:
    """Reported groundspeed against the speed implied by consecutive positions."""
    fig = go.Figure()
    if not telemetry.empty and not position_metrics.empty:
        fig.add_trace(go.Scatter(x=_x(telemetry, x_axis), y=telemetry["groundspeed"], mode="lines",
                                 name="Reported groundspeed"))
        mx = position_metrics["timestamp"] if x_axis == "timestamp" else position_metrics["record_index"]
        fig.add_trace(go.Scatter(x=mx, y=position_metrics["implied_speed_mps"],
                                 mode="lines", name="Position-derived speed", line=dict(dash="dot")))
    else:
        fig.add_annotation(text="Not enough data", showarrow=False)
    fig.update_yaxes(title_text="m/s")
    return _base_layout(fig, "Reported vs position-derived speed (different measurements)", 320)


def trajectory_figure(telemetry: pd.DataFrame, anomalies_df: pd.DataFrame, synthetic: bool = False) -> go.Figure:
    """Offline-safe trajectory plot (longitude vs latitude, true aspect ratio)."""
    fig = go.Figure()
    valid = telemetry.dropna(subset=["latitude", "longitude"]) if not telemetry.empty else telemetry
    if valid.empty:
        fig.add_annotation(text="No valid positions to plot", showarrow=False)
        return _base_layout(fig, "GPS trajectory", 480)
    fig.add_trace(go.Scatter(x=valid["longitude"], y=valid["latitude"], mode="lines", name="Trajectory",
                             line=dict(width=2, color="#4c78a8")))
    first, last = valid.iloc[0], valid.iloc[-1]
    fig.add_trace(go.Scatter(x=[first["longitude"]], y=[first["latitude"]], mode="markers", name="Start",
                             marker=dict(size=14, color="#2ca02c", line=dict(width=1, color="black"))))
    fig.add_trace(go.Scatter(x=[last["longitude"]], y=[last["latitude"]], mode="markers", name="End",
                             marker=dict(size=14, color="#111111", symbol="square")))
    if not anomalies_df.empty:
        located = anomalies_df.dropna(subset=["latitude", "longitude"])
        for severity in ("low", "medium", "high"):
            sub = located[located["severity"] == severity]
            if not sub.empty:
                fig.add_trace(go.Scatter(
                    x=sub["longitude"], y=sub["latitude"], mode="markers", name=f"{severity} anomaly",
                    text=sub["anomaly_type"] + " (" + sub["event_id"].astype(str) + ")",
                    hovertemplate="%{text}<extra></extra>",
                    marker=dict(size=11, color=SEVERITY_COLORS[severity], symbol="x",
                                line=dict(width=1, color="black"))))
    mean_lat = float(valid["latitude"].mean())
    fig.update_xaxes(title_text="Longitude")
    fig.update_yaxes(title_text="Latitude", scaleanchor="x", scaleratio=1.0 / max(math.cos(math.radians(mean_lat)), 0.01))
    if synthetic:
        fig.add_annotation(text=SYNTHETIC_TEXT, xref="paper", yref="paper", x=0.01, y=0.99, showarrow=False,
                           font=dict(color="#d62728", size=13), bgcolor="rgba(255,255,255,0.7)")
    return _base_layout(fig, "GPS trajectory (offline plot)", 520)


def build_folium_map(telemetry: pd.DataFrame, anomalies_df: pd.DataFrame, synthetic: bool = False,
                     online_tiles: bool = False, max_markers: int = 500):
    """Folium map with trajectory, start/end and anomaly markers (None if no valid position).

    Base-map tiles need the internet and are off by default; the vector layers do not.
    """
    import folium
    valid = telemetry.dropna(subset=["latitude", "longitude"]) if not telemetry.empty else telemetry
    if valid.empty:
        return None
    coords = list(zip(valid["latitude"], valid["longitude"]))
    m = folium.Map(location=coords[0], zoom_start=15, tiles="OpenStreetMap" if online_tiles else None,
                   control_scale=True)
    folium.PolyLine(coords, weight=3, color="#4c78a8", tooltip="Trajectory").add_to(m)
    folium.CircleMarker(coords[0], radius=9, color="black", weight=1, fill=True, fill_color="#2ca02c",
                        fill_opacity=1, tooltip="Start").add_to(m)
    folium.CircleMarker(coords[-1], radius=9, color="black", weight=1, fill=True, fill_color="#111111",
                        fill_opacity=1, tooltip="End").add_to(m)
    if not anomalies_df.empty:
        located = anomalies_df.dropna(subset=["latitude", "longitude"]).head(max_markers)
        for _, a in located.iterrows():
            html = (f"<b>{a['anomaly_type']}</b> ({a['severity']})<br>{a['timestamp']}<br>"
                    f"{a['observed']}<br>event {a['event_id']}")
            folium.CircleMarker((a["latitude"], a["longitude"]), radius=7, color="black", weight=1, fill=True,
                                fill_color=SEVERITY_COLORS[a["severity"]], fill_opacity=0.9,
                                tooltip=a["anomaly_type"], popup=folium.Popup(html, max_width=320)).add_to(m)
    lats, lons = valid["latitude"], valid["longitude"]
    m.fit_bounds([[float(lats.min()), float(lons.min())], [float(lats.max()), float(lons.max())]])
    if synthetic:
        banner = ("<div style='position:fixed;top:10px;left:50px;z-index:9999;background:rgba(255,255,255,0.85);"
                  f"color:#d62728;padding:4px 8px;font:bold 13px sans-serif;border:1px solid #d62728'>{SYNTHETIC_TEXT}</div>")
        m.get_root().html.add_child(folium.Element(banner))
    return m


# --------------------------------------------------------------- comparison
def summary_row(name: str, ingestion, detector_results, assessment) -> dict:
    """One row of the dataset-comparison table."""
    row = {"Dataset": name, "Origin": "Synthetic" if is_synthetic(ingestion.origin) else "User-supplied",
           "Records": ingestion.summary["total_records"], "Valid": ingestion.summary["valid_records"],
           "Invalid": ingestion.summary["invalid_records"], "Status": assessment.overall_status,
           "Score": assessment.total_score, "Anomalies": assessment.total_anomalies,
           "Events": len(assessment.events)}
    for label, res in detector_results:
        row[label] = len(res.anomalies)
    return row


def comparison_bar_figure(summary: pd.DataFrame) -> go.Figure:
    fig = go.Figure(go.Bar(x=summary["Dataset"], y=summary["Score"],
                           marker_color=[STATUS_COLORS.get(s, "gray") for s in summary["Status"]],
                           text=summary["Status"], hovertemplate="%{x}: score %{y} (%{text})<extra></extra>"))
    fig.update_yaxes(title_text="Integrity risk score")
    return _base_layout(fig, "Risk score by dataset (colour = status)", 340)


def series_comparison_figure(frames: dict[str, pd.DataFrame], column: str, title: str, unit: str = "") -> go.Figure:
    """Overlay one telemetry series from several datasets against record index."""
    fig = go.Figure()
    for name, frame in frames.items():
        if not frame.empty and column in frame:
            fig.add_trace(go.Scatter(x=frame["record_index"], y=frame[column], mode="lines", name=name))
    if not fig.data:
        fig.add_annotation(text="No data", showarrow=False)
    fig.update_xaxes(title_text="Record index")
    fig.update_yaxes(title_text=unit or None)
    return _base_layout(fig, f"{title} - comparison", 340)
