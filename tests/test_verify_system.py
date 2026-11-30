"""The final verification script must itself be correct and must be able to fail."""
import verify_system as vs


def test_all_quick_checks_pass():
    results = vs.run_checks(quick=True)
    failed = [(r.name, r.detail) for r in results if not r.ok]
    assert not failed, failed
    assert len(results) == 10


def test_cli_exit_code_and_report(capsys):
    assert vs.main(["--quick"]) == 0
    out = capsys.readouterr().out
    assert "10/10 checks passed" in out and "[FAIL]" not in out


def test_missing_file_is_detected(monkeypatch):
    monkeypatch.setattr(vs, "REQUIRED_FILES", vs.REQUIRED_FILES + ["src/does_not_exist.py"])
    ok, detail = vs.check_project_files()
    assert not ok and "does_not_exist" in detail


def test_changed_expectation_is_detected(monkeypatch):
    monkeypatch.setitem(vs.EXPECTED, "normal_gps", ("CRITICAL", 99, 9))
    ok, detail = vs.check_dataset_assessments()
    assert not ok and "normal_gps" in detail


def test_crashing_check_becomes_a_failure_not_a_crash(monkeypatch):
    def boom():
        raise RuntimeError("kaboom")
    monkeypatch.setattr(vs, "check_reports", boom)
    results = vs.run_checks(quick=True)
    failed = [r for r in results if not r.ok]
    assert len(failed) == 1 and failed[0].name == "CSV / JSON report generation"
    assert "RuntimeError: kaboom" in failed[0].detail
    assert len(results) == 10                                  # the other checks still ran
