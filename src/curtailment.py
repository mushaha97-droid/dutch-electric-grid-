"""Curtailment economics: hourly generation -> lost kWh and lost euros.

THE KEY ECONOMIC NUANCE (2026 full saldering / net metering):
a curtailed kWh is worth different amounts depending on whether, over the year,
it would have been
  * NETTED against household consumption  -> ~ retail tariff (~EUR 0.30/kWh), or
  * SURPLUS beyond annual consumption      -> ~ terugleververgoeding (much lower).
Under annual netting, only generation above annual consumption is true surplus.
We therefore split the curtailed energy by the annual surplus fraction and value
the two buckets separately. All tariffs/scenario numbers come from config.yaml.

The curtailment SCENARIO (who/when) is an explicit, documented assumption — see
docs/research-report.md and config `curtailment_scenario`.
"""
from __future__ import annotations

import pandas as pd

from src.config import load_config


def detect_peak_export_hours(gen: pd.Series, scenario: dict) -> pd.DatetimeIndex:
    """Hours the scenario curtails.

    On the ``sunniest_days_count`` highest-generation days, take the hours whose
    output exceeds ``threshold_pct_of_peak`` x the system peak export, capped at
    ``hours_per_event`` hours per day (the curtailment-event duration).
    """
    if gen.empty:
        return gen.index[:0]

    threshold = scenario["threshold_pct_of_peak"] * gen.max()
    n_days = scenario["sunniest_days_count"]
    hours_per_event = scenario["hours_per_event"]

    days = gen.index.normalize()
    daily_total = gen.groupby(days).sum()
    sunniest = daily_total.nlargest(n_days).index

    candidates = gen[(gen >= threshold) & days.isin(sunniest)]
    if candidates.empty:
        return gen.index[:0]

    # Cap to the top `hours_per_event` hours on each curtailed day.
    kept = (
        candidates.groupby(candidates.index.normalize(), group_keys=False)
        .apply(lambda day: day.nlargest(hours_per_event))
    )
    return kept.index.sort_values()


def apply_curtailment(gen: pd.Series, scenario: dict, tariffs: dict | None = None) -> dict:
    """Lost kWh and a two-bucket euro loss (netted vs surplus) for `scenario`.

    Tariffs and annual consumption default to config.yaml but can be overridden
    via `tariffs` (e.g. live dashboard sliders). Returns a dict with
    curtailed_kwh, the netted/surplus kWh split, the two euro buckets and their
    total, plus context fields for reporting.
    """
    if tariffs is None:
        tariffs = load_config()["tariffs"]
    peak_hours = detect_peak_export_hours(gen, scenario)
    curtailed_kwh = float(gen.loc[peak_hours].sum())

    annual_gen = float(gen.sum())
    consumption = float(tariffs["annual_consumption_kwh"])
    surplus_total = max(0.0, annual_gen - consumption)
    surplus_fraction = surplus_total / annual_gen if annual_gen > 0 else 0.0

    curtailed_surplus = curtailed_kwh * surplus_fraction
    curtailed_netted = curtailed_kwh - curtailed_surplus

    lost_eur_netted = curtailed_netted * tariffs["retail_eur_per_kwh"]
    lost_eur_surplus = curtailed_surplus * tariffs["terugleververgoeding_eur_per_kwh"]
    lost_eur_total = lost_eur_netted + lost_eur_surplus

    return {
        "curtailed_hours": int(len(peak_hours)),
        "curtailed_kwh": curtailed_kwh,
        "curtailed_netted_kwh": curtailed_netted,
        "curtailed_surplus_kwh": curtailed_surplus,
        "lost_eur_netted": lost_eur_netted,
        "lost_eur_surplus": lost_eur_surplus,
        "lost_eur_total": lost_eur_total,
        "annual_generation_kwh": annual_gen,
        "annual_consumption_kwh": consumption,
    }


if __name__ == "__main__":
    from src.pv_model import default_system, generate_hourly

    cfg = load_config()
    scenario = cfg["curtailment_scenario"]
    tariffs = cfg["tariffs"]

    gen = generate_hourly(default_system())
    r = apply_curtailment(gen, scenario)

    print("Curtailment scenario (config):", scenario)
    print("-" * 60)
    print(f"annual generation        : {r['annual_generation_kwh']:>8,.0f} kWh")
    print(f"annual consumption       : {r['annual_consumption_kwh']:>8,.0f} kWh")
    print(f"curtailed hours          : {r['curtailed_hours']:>8d}")
    print(f"curtailed energy         : {r['curtailed_kwh']:>8,.1f} kWh")
    print("-" * 60)
    print(f"  netted  {r['curtailed_netted_kwh']:>7,.1f} kWh @ "
          f"EUR {tariffs['retail_eur_per_kwh']:.2f}  -> EUR {r['lost_eur_netted']:>7,.2f}")
    print(f"  surplus {r['curtailed_surplus_kwh']:>7,.1f} kWh @ "
          f"EUR {tariffs['terugleververgoeding_eur_per_kwh']:.2f}  -> EUR {r['lost_eur_surplus']:>7,.2f}")
    print("-" * 60)
    print(f"  TOTAL lost euros                         -> EUR {r['lost_eur_total']:>7,.2f}")
    if r["curtailed_surplus_kwh"] == 0:
        print("\nnote: annual generation <= consumption, so under full saldering all "
              "curtailed kWh net against consumption (retail value); surplus bucket = 0.")
