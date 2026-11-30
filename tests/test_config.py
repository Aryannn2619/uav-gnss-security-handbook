"""Configuration tests: loading, aircraft profiles and 'no hardcoded thresholds'."""
import copy

import pytest
import yaml

from src.config_loader import ConfigError, apply_aircraft_profile, load_config
from src.gps_preprocessor import ingest_file
from src.risk_engine import analyze

REQUIRED_SECTIONS = {
    "sampling": ["expected_rate_hz", "interval_tolerance_fraction", "max_data_gap_s", "stale_after_s"],
    "earth": ["radius_m"],
    "validation": ["latitude_range", "longitude_range"],
    "position": ["noise_allowance_m", "jump_threshold_m", "max_implied_speed_mps",
                 "min_elapsed_for_speed_s", "reported_speed_margin_fraction"],
    "speed": ["max_groundspeed_mps", "max_speed_step_mps", "reported_vs_implied_tolerance_mps"],
    "acceleration": ["max_accel_mps2", "max_decel_mps2", "speed_uncertainty_mps", "min_elapsed_s"],
    "hdop": ["warning", "critical", "max_step", "fluctuation_window", "fluctuation_std"],
    "satellites": ["minimum_count", "warning_count", "max_sudden_drop", "constant_count_window_s"],
    "fix": ["valid_fix_types", "flap_transitions", "flap_window_s"],
    "altitude": ["max_jump_m", "max_vertical_speed_mps", "noise_allowance_m", "baro_comparison_enabled",
                 "baro_max_delta_change_m", "baro_window_records"],
    "risk": ["severity_weights", "families", "family_weights", "corroboration_factor",
             "correlation_window_s", "status_thresholds", "invalid_record_fraction"],
}


def test_config_has_every_documented_setting(cfg):
    for section, keys in REQUIRED_SECTIONS.items():
        assert section in cfg, section
        for key in keys:
            assert key in cfg[section], f"{section}.{key}"


def test_config_states_thresholds_need_calibration():
    text = open("config.yaml").read().lower()
    assert "calibrat" in text and "starting point" in text


def test_default_profile_applies_overrides(cfg):
    assert cfg["aircraft"]["active_profile"] == "flying_wing_default"
    assert cfg["speed"]["max_groundspeed_mps"] == 40.0 and cfg["acceleration"]["max_accel_mps2"] == 6.0


def test_profiles_do_not_leak_into_each_other():
    quad = load_config(profile="quad_reference")
    assert quad["speed"]["max_groundspeed_mps"] == 25.0
    assert quad["acceleration"]["max_accel_mps2"] == 8.0          # global value, not flying-wing's 6.0
    assert quad["position"]["jump_threshold_m"] == load_config()["position"]["jump_threshold_m"]


def test_unknown_profile_raises_with_helpful_message():
    with pytest.raises(ConfigError, match="Unknown aircraft profile 'nope'.*flying_wing_default"):
        load_config(profile="nope")


def test_misconfigured_active_profile_raises(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump({"aircraft": {"active_profile": "ghost", "profiles": {"real": {}}}}))
    with pytest.raises(ConfigError, match="ghost"):
        load_config(p)


def test_config_without_aircraft_section_still_loads(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("speed: {max_groundspeed_mps: 10}\n")
    assert load_config(p)["speed"]["max_groundspeed_mps"] == 10


def test_profile_with_empty_body_is_allowed(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("aircraft:\n  active_profile: plain\n  profiles:\n    plain:\n")
    assert load_config(p)["aircraft"]["active_profile"] == "plain"


@pytest.mark.parametrize("text,match", [("", "empty or not a mapping"), ("- a\n- b\n", "not a mapping"),
                                        ("a: [unclosed\n", "not valid YAML")])
def test_unusable_config_files_raise(tmp_path, text, match):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    with pytest.raises(ConfigError, match=match):
        load_config(p)


def test_missing_config_file_raises(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "absent.yaml")


def test_applying_a_profile_does_not_mutate_the_input():
    raw = yaml.safe_load(open("config.yaml"))
    snapshot = copy.deepcopy(raw)
    apply_aircraft_profile(raw, "quad_reference")
    assert raw == snapshot


# --------------------------------------------- thresholds really drive detection
LOOSE = {
    "position": {"jump_threshold_m": 1e9, "max_implied_speed_mps": 1e9},
    "speed": {"max_groundspeed_mps": 1e9, "max_speed_step_mps": 1e9, "reported_vs_implied_tolerance_mps": 1e9},
    "acceleration": {"max_accel_mps2": 1e9, "max_decel_mps2": 1e9},
    "hdop": {"warning": 1e9, "critical": 1e9, "max_step": 1e9, "fluctuation_std": 1e9},
    "satellites": {"minimum_count": 0, "warning_count": 0, "max_sudden_drop": 1e9},
    "altitude": {"max_jump_m": 1e9, "max_vertical_speed_mps": 1e9},
    "sampling": {"max_data_gap_s": 1e9, "interval_tolerance_fraction": 1e9},
}
STRUCTURAL = {"duplicate_timestamp", "backward_timestamp", "negative_groundspeed", "invalid_records"}


def with_overrides(cfg, overrides):
    out = copy.deepcopy(cfg)
    for section, values in overrides.items():
        out[section].update(values)
    return out


def test_with_all_thresholds_relaxed_only_structural_faults_remain(cfg, project_root):
    """If any detector had a hardcoded threshold, it would still fire here."""
    loose = with_overrides(cfg, LOOSE)
    for name in ("mixed_anomalies", "speed_anomaly", "position_jump", "hdop_anomaly", "gps_dropout"):
        ing = ingest_file(project_root / "datasets" / f"{name}.csv", loose)
        _, a = analyze(ing.telemetry, loose, ing.summary)
        assert set(a.anomalies_df["anomaly_type"]) <= STRUCTURAL, (name, set(a.anomalies_df["anomaly_type"]))


def test_tight_thresholds_flag_normal_data(cfg, project_root):
    tight = with_overrides(cfg, {"position": {"noise_allowance_m": 0.0, "jump_threshold_m": 0.5,
                                              "reported_speed_margin_fraction": 0.0},
                                 "hdop": {"warning": 0.5}, "satellites": {"warning_count": 99},
                                 "speed": {"max_groundspeed_mps": 5.0}})
    ing = ingest_file(project_root / "datasets" / "normal_gps.csv", tight)
    _, a = analyze(ing.telemetry, tight, ing.summary)
    assert {"position_jump", "high_hdop", "low_satellite_count", "excessive_groundspeed"} <= set(a.anomalies_df["anomaly_type"])
