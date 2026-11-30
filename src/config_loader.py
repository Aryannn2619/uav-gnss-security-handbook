"""Configuration loading for the GNSS Integrity Monitor.

Reads config.yaml and optionally applies the active aircraft profile on top of
the global values, so detectors never need hardcoded thresholds.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.yaml"


class ConfigError(Exception):
    """Raised when the configuration file is missing or unusable."""


def load_config(path: str | Path | None = None, profile: str | None = None) -> dict[str, Any]:
    """Load config.yaml and return it with an aircraft profile applied (the given one, else the active one)."""
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    try:
        with config_path.open("r", encoding="utf-8") as fh:
            config = yaml.safe_load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {config_path}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"Configuration file is not valid YAML: {exc}") from exc
    if not isinstance(config, dict):
        raise ConfigError(f"Configuration file is empty or not a mapping: {config_path}")
    return apply_aircraft_profile(config, profile)


def _deep_merge(base: dict, override: dict) -> dict:
    """Return a copy of base with override merged in recursively."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def apply_aircraft_profile(config: dict[str, Any], profile: str | None = None) -> dict[str, Any]:
    """Overlay the chosen (or active) aircraft profile onto the global thresholds.

    An unknown profile name is an error, so a typo cannot silently fall back to the wrong limits.
    """
    aircraft = config.get("aircraft", {}) or {}
    profiles = aircraft.get("profiles", {}) or {}
    name = profile or aircraft.get("active_profile")
    if name is None:
        return config
    if name not in profiles:
        raise ConfigError(f"Unknown aircraft profile '{name}'. Available profiles: "
                          f"{', '.join(profiles) or 'none defined'}")
    overrides = {k: v for k, v in (profiles[name] or {}).items() if k != "description"}
    result = _deep_merge(config, overrides)
    result.setdefault("aircraft", {})["active_profile"] = name
    return result
