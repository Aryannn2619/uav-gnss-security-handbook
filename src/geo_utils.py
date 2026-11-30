"""Geographic helper functions (pure maths, no I/O).

All functions accept scalars, NumPy arrays or pandas Series and return NumPy
results of the same shape.
"""
from __future__ import annotations

import numpy as np

EARTH_RADIUS_M = 6_371_000.0  # mean Earth radius; overridden by config.yaml (earth.radius_m)


def haversine_m(lat1, lon1, lat2, lon2, radius_m: float = EARTH_RADIUS_M):
    """Great-circle distance in metres between two points given in degrees.

    a = sin^2(dphi/2) + cos(phi1) * cos(phi2) * sin^2(dlambda/2)
    d = 2 * R * asin(sqrt(a))

    Accuracy note: the spherical Earth model differs from WGS-84 by up to about
    0.3 %, which is negligible next to GNSS noise for the distances used here.
    """
    phi1 = np.radians(np.asarray(lat1, dtype=float))
    phi2 = np.radians(np.asarray(lat2, dtype=float))
    dphi = phi2 - phi1
    dlmb = np.radians(np.asarray(lon2, dtype=float)) - np.radians(np.asarray(lon1, dtype=float))
    a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlmb / 2.0) ** 2
    a = np.clip(a, 0.0, 1.0)  # guard against rounding just above 1
    return 2.0 * radius_m * np.arcsin(np.sqrt(a))


def initial_bearing_deg(lat1, lon1, lat2, lon2):
    """Initial great-circle bearing from point 1 to point 2, degrees clockwise from north (0-360)."""
    phi1 = np.radians(np.asarray(lat1, dtype=float))
    phi2 = np.radians(np.asarray(lat2, dtype=float))
    dlmb = np.radians(np.asarray(lon2, dtype=float)) - np.radians(np.asarray(lon1, dtype=float))
    x = np.sin(dlmb) * np.cos(phi2)
    y = np.cos(phi1) * np.sin(phi2) - np.sin(phi1) * np.cos(phi2) * np.cos(dlmb)
    return (np.degrees(np.arctan2(x, y)) + 360.0) % 360.0


def consecutive_distances_m(latitudes, longitudes, radius_m: float = EARTH_RADIUS_M) -> np.ndarray:
    """Distance from each point to the previous one; element 0 is NaN."""
    lat = np.asarray(latitudes, dtype=float)
    lon = np.asarray(longitudes, dtype=float)
    out = np.full(lat.shape, np.nan)
    if lat.size > 1:
        out[1:] = haversine_m(lat[:-1], lon[:-1], lat[1:], lon[1:], radius_m)
    return out
