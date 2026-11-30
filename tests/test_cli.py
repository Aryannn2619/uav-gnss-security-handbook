"""Command-line interface tests."""
import subprocess
import sys

import pytest

import main as cli


@pytest.fixture
def sandbox_root(tmp_path, monkeypatch):
    """Redirect saved output away from the real project folders."""
    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    return tmp_path


def run_cli(project_root, name, *extra):
    return cli.main(["--input", str(project_root / "datasets" / f"{name}.csv"), *extra])


def test_normal_dataset_exit_code_and_summary(capsys, sandbox_root, project_root):
    assert run_cli(project_root, "normal_gps", "--no-save") == 0
    out = capsys.readouterr().out
    assert "Overall status : NORMAL" in out and "SYNTHETIC" in out
    assert "not confirmation of gps spoofing" in out.lower()


def test_no_save_writes_nothing(capsys, sandbox_root, project_root):
    run_cli(project_root, "mixed_anomalies", "--no-save")
    assert list(sandbox_root.iterdir()) == []


def test_save_creates_processed_and_report_files(capsys, sandbox_root, project_root):
    run_cli(project_root, "mixed_anomalies")
    names = sorted(p.name for p in sandbox_root.rglob("*") if p.is_file())
    assert names == ["mixed_anomalies_anomalies.csv", "mixed_anomalies_events.csv",
                     "mixed_anomalies_invalid_records.csv", "mixed_anomalies_processed.csv",
                     "mixed_anomalies_report.json", "mixed_anomalies_validation_issues.csv"]


def test_verbose_lists_individual_anomalies(capsys, sandbox_root, project_root):
    run_cli(project_root, "position_jump", "--no-save", "--verbose")
    out = capsys.readouterr().out
    assert "DETECTOR DETAILS" in out and "position_jump" in out


def test_missing_input_file_is_reported_not_raised(capsys, tmp_path):
    code = cli.main(["--input", str(tmp_path / "nope.csv"), "--no-save"])
    out = capsys.readouterr().out
    assert code == 1 and "not found" in out and "CRITICAL" in out


def test_empty_input_file(capsys, tmp_path):
    empty = tmp_path / "e.csv"
    empty.write_text("")
    assert cli.main(["--input", str(empty), "--no-save"]) == 1
    assert "CRITICAL" in capsys.readouterr().out


def test_bad_config_path(capsys, tmp_path, project_root):
    code = cli.main(["--input", str(project_root / "datasets" / "normal_gps.csv"),
                     "--config", str(tmp_path / "missing.yaml")])
    assert code == 2 and "Configuration error" in capsys.readouterr().err


def test_unknown_profile_is_an_error(capsys, project_root):
    code = cli.main(["--input", str(project_root / "datasets" / "normal_gps.csv"), "--profile", "typo"])
    err = capsys.readouterr().err
    assert code == 2 and "Unknown aircraft profile 'typo'" in err and "flying_wing_default" in err


def test_profile_changes_the_limits_actually_used(capsys, sandbox_root, project_root):
    """The selected aircraft profile must reach the detectors, not just the config object."""
    expected = {}
    for profile in ("flying_wing_default", "quad_reference"):
        run_cli(project_root, "speed_anomaly", "--profile", profile)
        text = (sandbox_root / "data" / "reports" / "speed_anomaly_anomalies.csv").read_text()
        expected[profile] = "<= 40 m/s" in text, "<= 25 m/s" in text
    assert expected["flying_wing_default"] == (True, False)
    assert expected["quad_reference"] == (False, True)


def test_input_argument_is_required(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2


def test_real_subprocess_invocation(project_root):
    proc = subprocess.run([sys.executable, "main.py", "--input", "datasets/position_jump.csv", "--no-save"],
                          cwd=project_root, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "GNSS INTEGRITY ASSESSMENT" in proc.stdout and "DEGRADED" in proc.stdout
