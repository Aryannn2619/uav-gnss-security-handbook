#!/usr/bin/env python3
"""One-command verification of the whole GNSS Integrity Monitor installation.

    python verify_system.py                 # all checks except the (slower) test suite
    python verify_system.py --quick         # skip the dashboard check too
    python verify_system.py --with-tests    # also run the pytest suite (without slow tests)

Exit code 0 means every check passed. Nothing here needs the internet or any hardware.
"""
from __future__ import annotations

import argparse
import ast
import importlib
import importlib.metadata as metadata
import json
import logging
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

for _name in ("streamlit", "streamlit.runtime.scriptrunner_utils.script_run_context"):
    logging.getLogger(_name).setLevel(logging.ERROR)     # importing Streamlit outside its server is harmless

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED_FILES = [
    "main.py", "requirements.txt", "README.md", "config.yaml", "generate_datasets.py", "verify_system.py",
    "src/__init__.py", "src/config_loader.py", "src/data_loader.py", "src/data_validator.py",
    "src/gps_preprocessor.py", "src/geo_utils.py", "src/risk_engine.py", "src/report_generator.py",
    "src/gps_receiver.py", "src/detectors/__init__.py", "src/detectors/base.py",
    "src/detectors/position_detector.py", "src/detectors/speed_detector.py",
    "src/detectors/acceleration_detector.py", "src/detectors/timestamp_detector.py",
    "src/detectors/hdop_detector.py", "src/detectors/satellite_detector.py", "src/detectors/fix_detector.py",
    "src/detectors/altitude_detector.py", "dashboard/app.py", "dashboard/visualizations.py",
    "tests/test_data_validator.py", "tests/test_position_detector.py", "tests/test_speed_detector.py",
    "tests/test_timestamp_detector.py", "tests/test_risk_engine.py", "data/raw", "data/processed",
    "data/reports", "datasets/sample_nmea.txt",
]
DATASETS = ["normal_gps", "position_jump", "speed_anomaly", "timestamp_anomaly", "hdop_anomaly",
            "gps_dropout", "invalid_coordinates", "mixed_anomalies"]
# dataset -> (overall status, raw anomalies, grouped events)
EXPECTED = {
    "normal_gps": ("NORMAL", 0, 0), "position_jump": ("DEGRADED", 2, 1), "speed_anomaly": ("DEGRADED", 14, 2),
    "timestamp_anomaly": ("DEGRADED", 3, 3), "hdop_anomaly": ("DEGRADED", 6, 4), "gps_dropout": ("WARNING", 1, 1),
    "invalid_coordinates": ("WARNING", 2, 2), "mixed_anomalies": ("CRITICAL", 26, 9),
}
DEPENDENCIES = {"numpy": "numpy", "pandas": "pandas", "yaml": "PyYAML", "streamlit": "streamlit",
                "plotly": "plotly", "folium": "folium", "streamlit_folium": "streamlit-folium",
                "serial": "pyserial", "pytest": "pytest"}
SCANNED_FILES = ["src", "dashboard", "main.py", "generate_datasets.py"]
NETWORK_MODULES = {"requests", "urllib", "urllib3", "http", "socket", "aiohttp", "httpx", "ftplib", "smtplib"}


@dataclass
class Result:
    name: str
    ok: bool
    detail: str


def _python_files(names):
    for name in names:
        path = ROOT / name
        yield from ([path] if path.is_file() else sorted(path.rglob("*.py")))


# ----------------------------------------------------------------------- checks
def check_python_and_dependencies():
    if sys.version_info < (3, 10):
        return False, f"Python {sys.version.split()[0]} is too old (need 3.10+)"
    versions, missing = [], []
    for module, dist in DEPENDENCIES.items():
        try:
            importlib.import_module(module)
            versions.append(f"{dist} {metadata.version(dist)}")
        except Exception:
            missing.append(dist)
    if missing:
        return False, "missing: " + ", ".join(missing) + "  (run: pip install -r requirements.txt)"
    return True, f"Python {sys.version.split()[0]}; " + ", ".join(versions)


def check_project_files():
    missing = [f for f in REQUIRED_FILES if not (ROOT / f).exists()]
    return (not missing), (f"missing: {', '.join(missing)}" if missing else f"{len(REQUIRED_FILES)} required files/folders present")


def check_configuration():
    from src.config_loader import load_config
    cfg = load_config()
    profiles = list(cfg["aircraft"]["profiles"])
    for name in profiles:
        load_config(profile=name)
    needed = ["sampling", "position", "speed", "acceleration", "hdop", "satellites", "fix", "altitude", "risk", "receiver"]
    absent = [s for s in needed if s not in cfg]
    return (not absent), (f"missing sections {absent}" if absent else f"all sections present; profiles: {', '.join(profiles)}")


def check_datasets_reproducible():
    import generate_datasets as gen
    with tempfile.TemporaryDirectory() as tmp:
        gen.generate_all(Path(tmp))
        stale = [n for n in DATASETS if not (ROOT / "datasets" / f"{n}.csv").is_file()
                 or (ROOT / "datasets" / f"{n}.csv").read_bytes() != (Path(tmp) / f"{n}.csv").read_bytes()]
    return (not stale), (f"out of date: {stale} (run python generate_datasets.py)" if stale
                         else "8 datasets match the seeded generator byte-for-byte")


def check_dataset_assessments():
    from src.config_loader import load_config
    from src.gps_preprocessor import ingest_file
    from src.risk_engine import analyze
    cfg = load_config()
    problems = []
    for name in DATASETS:
        ing = ingest_file(ROOT / "datasets" / f"{name}.csv", cfg)
        _, a = analyze(ing.telemetry, cfg, ing.summary)
        got = (a.overall_status, a.total_anomalies, len(a.events))
        if got != EXPECTED[name]:
            problems.append(f"{name}: expected {EXPECTED[name]}, got {got}")
    return (not problems), ("; ".join(problems) if problems else "all 8 datasets give the expected status, anomaly and event counts")


def check_reports():
    from src.config_loader import load_config
    from src.gps_preprocessor import ingest_file
    from src.report_generator import write_reports
    from src.risk_engine import analyze
    cfg = load_config()
    ing = ingest_file(ROOT / "datasets" / "mixed_anomalies.csv", cfg)
    _, a = analyze(ing.telemetry, cfg, ing.summary)
    with tempfile.TemporaryDirectory() as tmp:
        csv_path, events_path, json_path = write_reports(Path(tmp), "mixed", ing, a, cfg)
        data = json.loads(json_path.read_text())
        ok = (csv_path.stat().st_size > 0 and events_path.stat().st_size > 0 and data["overall_status"] == "CRITICAL"
              and "not confirmation of GPS spoofing" in data["disclaimer"] and "SYNTHETIC" in data["data_origin"]
              and len(data["anomalies"]) == a.total_anomalies)
    return ok, "CSV, events CSV and JSON written; JSON carries status, disclaimer and synthetic origin" if ok else "report content incorrect"


def check_bad_input_robustness():
    from src.config_loader import load_config
    from src.gps_preprocessor import ingest_file
    from src.risk_engine import analyze
    cfg = load_config()
    samples = {"empty": b"", "header only": b"timestamp,latitude,longitude\n", "binary noise": bytes(range(256)) * 8,
               "missing columns": b"a,b\n1,2\n", "NaN and text": b"timestamp,latitude,longitude,altitude,groundspeed,course,"
               b"satellites,hdop,vdop,fix_type\nx,nan,abc,,,,,,,\n"}
    with tempfile.TemporaryDirectory() as tmp:
        for label, data in samples.items():
            path = Path(tmp) / "bad.csv"
            path.write_bytes(data)
            ing = ingest_file(path, cfg)
            _, a = analyze(ing.telemetry, cfg, ing.summary)
            s = ing.summary
            if s["total_records"] != s["valid_records"] + s["invalid_records"]:
                return False, f"record accounting broke on '{label}'"
    return True, f"{len(samples)} kinds of bad input handled without a crash and with every record accounted for"


def check_receiver_replay_and_read_only():
    import src.gps_receiver as rx
    from src.config_loader import load_config
    from src.gps_preprocessor import ingest_file
    from src.risk_engine import analyze
    cfg = load_config()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "replay.csv"
        rec = rx.ReceiverRecorder(lambda: rx.FileLineSource(ROOT / "datasets" / "sample_nmea.txt"),
                                  rx.CsvRecordWriter(out), {"reconnect": False}, notify=lambda m: None)
        stats = rec.run()
        ing = ingest_file(out, cfg)
        _, a = analyze(ing.telemetry, cfg, ing.summary)

    class Port:
        def readline(self):
            return b""

        def write(self, data):
            raise AssertionError("write must never be reachable")
    guarded = rx.ReadOnlyPort(Port())
    try:
        guarded.write(b"x")
        blocked = False
    except PermissionError:
        blocked = True
    ok = stats.records_written == 60 and a.overall_status == "NORMAL" and blocked
    return ok, ("NMEA replay -> 60 records -> NORMAL; write access to the port is blocked" if ok
                else f"records={stats.records_written}, status={a.overall_status}, write blocked={blocked}")


def check_dashboard():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=120).run()
    if at.exception:
        return False, f"dashboard raised: {at.exception[0].value}"
    labels = {m.label: m.value for m in at.metric}
    ok = len(at.tabs) == 6 and labels.get("Total records") == "295"
    return ok, "dashboard renders 6 tabs and the overview metrics without errors" if ok else f"unexpected content: {labels}"


def check_source_hygiene():
    problems = []
    for path in _python_files(SCANNED_FILES):
        text = path.read_text(encoding="utf-8")
        for marker in ("TODO", "FIXME", "NotImplementedError"):
            if marker in text:
                problems.append(f"{path.relative_to(ROOT)}: contains {marker}")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.FunctionDef):
                body = [b for b in node.body if not (isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant)
                                                     and isinstance(b.value.value, str))]
                if body and all(isinstance(b, ast.Pass) for b in body):
                    problems.append(f"{path.relative_to(ROOT)}: stub function {node.name}")
    return (not problems), ("; ".join(problems) if problems else "no TODO markers or stub functions")


def check_offline_guarantee():
    hits = []
    for path in _python_files(["src", "main.py", "generate_datasets.py"]):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            mods = ([a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import)
                    else [node.module.split(".")[0]] if isinstance(node, ast.ImportFrom) and node.module else [])
            hits += [f"{path.relative_to(ROOT)} imports {m}" for m in mods if m in NETWORK_MODULES]
    return (not hits), ("; ".join(hits) if hits else "analysis, receiver and generator code import no network libraries")


def check_test_suite():
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-m", "not slow", "-p", "no:cacheprovider"],
                          cwd=ROOT, capture_output=True, text=True, timeout=900)
    last = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip()[-200:]
    return proc.returncode == 0, last


def run_checks(quick: bool = False, with_tests: bool = False) -> list:
    checks = [("Python and dependencies", check_python_and_dependencies), ("Project structure", check_project_files),
              ("Configuration and aircraft profiles", check_configuration),
              ("Datasets reproducible and current", check_datasets_reproducible),
              ("Dataset assessments (golden results)", check_dataset_assessments),
              ("CSV / JSON report generation", check_reports),
              ("Bad-input robustness", check_bad_input_robustness),
              ("Receiver replay and read-only guard", check_receiver_replay_and_read_only),
              ("Source hygiene (no TODOs or stubs)", check_source_hygiene),
              ("Offline guarantee (no network imports)", check_offline_guarantee)]
    if not quick:
        checks.append(("Streamlit dashboard", check_dashboard))
    if with_tests:
        checks.append(("pytest suite (excluding slow tests)", check_test_suite))
    results = []
    for name, fn in checks:
        try:
            ok, detail = fn()
        except Exception as exc:                       # a crashing check is a failed check, never a crash
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        results.append(Result(name, bool(ok), detail))
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify the GNSS Integrity Monitor installation.")
    parser.add_argument("--quick", action="store_true", help="skip the dashboard check")
    parser.add_argument("--with-tests", action="store_true", help="also run the pytest suite (without slow tests)")
    args = parser.parse_args(argv)
    print("GNSS Integrity Monitor - system verification\n" + "=" * 60)
    results = run_checks(args.quick, args.with_tests)
    for r in results:
        print(f"[{'PASS' if r.ok else 'FAIL'}] {r.name}\n       {r.detail}")
    passed = sum(r.ok for r in results)
    print("=" * 60 + f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
