"""Bridge: feed-in congestion severity -> assumed curtailment scenario.

This links structural feed-in (teruglevering) congestion to an OPERATIONAL
curtailment frequency as a transparent modelling ASSUMPTION — it is NOT an
empirically proven correlation. The real driver of residential PV curtailment is
local low-voltage / overvoltage constraints that regional congestion registers
(like the ACM register) do not fully capture; here we use regional feed-in
severity only as a documented, adjustable proxy.

Every scaling factor lives in config.yaml under `bridge.severity_scaling`, so
users can tune the assumption (a future UI slider). Higher severity scales the
base curtailment scenario UP: more curtailed days, longer events, and a lower
peak threshold (so more hours qualify). See docs/methodology.md.
"""
from __future__ import annotations

from src.config import load_config


def severity_to_curtailment(feedin_severity: int, base_scenario: dict,
                            config: dict | None = None) -> dict:
    """Scale a base curtailment scenario by feed-in severity (0..3).

    Returns a scenario dict of the same shape ``curtailment.apply_curtailment``
    expects (threshold_pct_of_peak, hours_per_event, sunniest_days_count).
    Severity 0 -> no curtailment; 3 -> most aggressive. The scaling is a
    documented assumption (see module docstring), not a measured relationship.
    """
    cfg = config or load_config()
    scaling = cfg["bridge"]["severity_scaling"]
    sev = int(feedin_severity)
    if sev not in scaling:
        raise KeyError(f"Unknown feed-in severity {sev}; expected one of {sorted(scaling)}")
    f = scaling[sev]
    return {
        "threshold_pct_of_peak": base_scenario["threshold_pct_of_peak"] * f["threshold_factor"],
        "hours_per_event": int(round(base_scenario["hours_per_event"] * f["hours_factor"])),
        "sunniest_days_count": int(round(base_scenario["sunniest_days_count"] * f["days_factor"])),
    }


if __name__ == "__main__":
    from src.curtailment import apply_curtailment
    from src.pv_model import default_system, generate_hourly

    cfg = load_config()
    base = cfg["curtailment_scenario"]
    gen = generate_hourly(default_system())

    print("feed-in severity -> scaled scenario -> lost euros (on the 2.1 generation series)")
    print("-" * 78)
    losses = []
    for sev in (0, 1, 2, 3):
        sc = severity_to_curtailment(sev, base, cfg)
        r = apply_curtailment(gen, sc)
        losses.append(r["lost_eur_total"])
        print(f"severity {sev}: days={sc['sunniest_days_count']:>2} hours={sc['hours_per_event']} "
              f"thr={sc['threshold_pct_of_peak']:.2f}  ->  "
              f"curtailed {r['curtailed_kwh']:6.1f} kWh, lost EUR {r['lost_eur_total']:7.2f}")
    print("-" * 78)
    mono = all(b >= a for a, b in zip(losses, losses[1:]))
    print(f"monotonically increasing lost euros: {mono}  ({[round(x, 2) for x in losses]})")
