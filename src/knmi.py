"""Independent cross-check of the PVGIS PV model using KNMI station data.

This is OPTIONAL validation: it drives the *same* pvlib ModelChain as
``pv_model`` but from KNMI-measured global radiation instead of PVGIS, so a
close annual agreement is evidence the irradiance->PV pipeline is sound.

Access (VERIFIED live 2026-06-25): the classic KNMI "uurgegevens" service at
``https://www.daggegevens.knmi.nl/klimatologie/uurgegevens`` returns hourly
station data with **no API key** (unlike the newer KNMI Data Platform, which
does require a key). Relevant columns:
  * Q  = global radiation (J/cm² per hourly division)  -> GHI
  * T  = air temperature at 1.5 m (0.1 °C)
  * FH = hourly mean wind speed (0.1 m/s)
Times are in UT; ``HH`` is the hour-ENDING (uurvak HH spans HH-1 -> HH UTC).

Default station 260 = De Bilt, co-located with the anchor in config.yaml.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import pvlib
import requests

from src.config import load_config
from src.pv_model import RAW_DIR, ac_to_kw, build_modelchain, default_system, generate_hourly

_KNMI_URL = "https://www.daggegevens.knmi.nl/klimatologie/uurgegevens"
_COLS = ["STN", "YYYYMMDD", "HH", "T", "FH", "Q"]


def _fetch_knmi(station: str, year: int) -> pd.DataFrame:
    """Download (cached) hourly T/FH/Q for a station+year; index = UTC datetimes."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    cache = RAW_DIR / f"knmi_{station}_{year}.txt"
    if cache.exists() and cache.stat().st_size > 0:
        text = cache.read_text(encoding="utf-8")
    else:
        params = {
            "stns": str(station),
            "vars": "T:FH:Q",
            "start": f"{year}010101",
            "end": f"{year}123124",
        }
        resp = requests.post(_KNMI_URL, data=params, timeout=120)
        resp.raise_for_status()
        text = resp.text
        cache.write_text(text, encoding="utf-8")

    df = pd.read_csv(
        io.StringIO(text), comment="#", header=None, names=_COLS,
        sep=",", skipinitialspace=True,
    )
    for c in _COLS:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # HH is hour-ending in UT: timestamp = date + (HH-1) hours, UTC.
    ts = pd.to_datetime(df["YYYYMMDD"].astype(int).astype(str), format="%Y%m%d") \
        + pd.to_timedelta(df["HH"].astype(int) - 1, unit="h")
    df.index = ts.dt.tz_localize("UTC")
    return df[["T", "FH", "Q"]]


def load_knmi_ghi(station: str, year: int) -> pd.Series:
    """Hourly GHI in W/m², tz-aware Europe/Amsterdam.

    KNMI Q is global radiation in J/cm² per hour; convert with
    ``W/m² = Q * 10000 / 3600`` (1 J/cm² = 10000 J/m², averaged over 3600 s).
    """
    df = _fetch_knmi(station, year)
    ghi = (df["Q"].fillna(0.0) * 10000.0 / 3600.0).clip(lower=0.0)
    ghi.name = "ghi"
    return ghi.tz_convert("Europe/Amsterdam")


def generate_hourly_from_knmi(system: dict, station: str, year: int) -> pd.Series:
    """Hourly AC output (kW) from KNMI irradiance, via the same ModelChain.

    Decomposes measured GHI into DNI/DHI (Erbs), then runs the shared PVWatts
    ModelChain (which transposes to plane-of-array, applies cell temperature,
    DC and the clipping inverter). Returns a tz-aware Europe/Amsterdam series.
    """
    df = _fetch_knmi(station, year).tz_convert("Europe/Amsterdam")
    ghi = (df["Q"].fillna(0.0) * 10000.0 / 3600.0).clip(lower=0.0)
    temp_air = (df["T"] / 10.0).interpolate()
    wind_speed = (df["FH"] / 10.0).clip(lower=0.0).interpolate()

    loc = system["location"]
    solpos = pvlib.solarposition.get_solarposition(
        ghi.index, loc["latitude"], loc["longitude"], altitude=loc["altitude"],
        temperature=temp_air,
    )
    decomp = pvlib.irradiance.erbs(ghi, solpos["apparent_zenith"], ghi.index)

    weather = pd.DataFrame({
        "ghi": ghi,
        "dni": decomp["dni"],
        "dhi": decomp["dhi"],
        "temp_air": temp_air,
        "wind_speed": wind_speed,
    })

    mc = build_modelchain(system)
    mc.run_model(weather)              # run_model transposes GHI/DNI/DHI -> POA
    return ac_to_kw(mc.results.ac, system)


if __name__ == "__main__":
    system = default_system()
    station, year = "260", load_config()["irradiance"]["reference_year"]
    print(f"KNMI cross-check: station {station}, year {year} "
          f"vs PVGIS typical year (from pv_model)")

    pvgis = generate_hourly(system)
    knmi = generate_hourly_from_knmi(system, station, year)
    cap = system["capacity_kwp"]

    pvgis_kwh, knmi_kwh = float(pvgis.sum()), float(knmi.sum())
    diff_pct = (knmi_kwh - pvgis_kwh) / pvgis_kwh * 100.0
    print(f"PVGIS (2.1) : {pvgis_kwh:,.0f} kWh  ({pvgis_kwh / cap:,.0f} kWh/kWp)")
    print(f"KNMI {year}  : {knmi_kwh:,.0f} kWh  ({knmi_kwh / cap:,.0f} kWh/kWp)")
    print(f"difference  : {diff_pct:+.1f}%  "
          f"({'WITHIN' if abs(diff_pct) <= 15 else 'OUTSIDE'} ±15%)")
