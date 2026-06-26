"""Smoke tests for the config loader and bridge — enough to prove the skeleton
is wired up before any data or modelling exists.
"""
from src.bridge import severity_to_curtailment
from src.config import load_config


def test_config_loads_required_sections():
    cfg = load_config()
    for section in ("tariffs", "system", "irradiance", "curtailment_scenario", "bridge"):
        assert section in cfg, f"missing config section: {section}"
    # system carries the PV spec + a nested location
    for key in ("capacity_kwp", "tilt_deg", "azimuth_deg", "inverter_ac_cap_kw", "location"):
        assert key in cfg["system"], f"missing system key: {key}"


def test_bridge_severity_scaling_present():
    cfg = load_config()
    scaling = cfg["bridge"]["severity_scaling"]
    for sev in (0, 1, 2, 3):
        assert sev in scaling


def test_bridge_scenarios_monotonic():
    cfg = load_config()
    base = cfg["curtailment_scenario"]
    scen = [severity_to_curtailment(s, base, cfg) for s in (0, 1, 2, 3)]
    days = [s["sunniest_days_count"] for s in scen]
    assert days == sorted(days), "curtailed days should not decrease with severity"
    assert days[0] == 0, "severity 0 should mean no curtailment"
