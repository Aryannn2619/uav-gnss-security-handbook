"""Shared fixtures for the Phase 8 tests (older test modules define their own)."""
from pathlib import Path

import pytest

from src.config_loader import load_config
from src.gps_preprocessor import ingest_file
from src.risk_engine import analyze

ROOT = Path(__file__).resolve().parent.parent
DATASETS = ["normal_gps", "position_jump", "speed_anomaly", "timestamp_anomaly",
            "hdop_anomaly", "gps_dropout", "invalid_coordinates", "mixed_anomalies"]


@pytest.fixture(scope="session")
def project_root():
    return ROOT


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def analyze_dataset(cfg):
    """analyze_dataset(name) -> (ingestion, detector_results, assessment); results are cached."""
    cache = {}

    def run(name):
        if name not in cache:
            ing = ingest_file(ROOT / "datasets" / f"{name}.csv", cfg)
            results, assessment = analyze(ing.telemetry, cfg, ing.summary)
            cache[name] = (ing, results, assessment)
        return cache[name]
    return run
