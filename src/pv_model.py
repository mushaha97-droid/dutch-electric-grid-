"""Temporal layer: hourly residential PV output for one representative system.

Pulls plane-of-array irradiance + air temperature + wind from **PVGIS** via
``pvlib.iotools.get_pvgis_hourly`` (no API key needed), then runs a pvlib
``ModelChain`` for the temperature -> DC -> inverter chain
(``run_model_from_poa``; PVGIS already does the transposition for the configured
tilt/azimuth). All system specs come from config.yaml — nothing is hard-coded.

Returns an 8760-row hourly AC series in kW (numerically = kWh per hour),
tz-aware Europe/Amsterdam.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pvlib
from pvlib.iotools import get_pvgis_hourly
from pvlib.location import Location
from pvlib.modelchain import ModelChain
from pvlib.pvsystem import PVSystem
from pvlib.temperature import TEMPERATURE_MODEL_PARAMETERS

from src.config import load_config

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

# PVWatts assumptions (documented, adjustable here):
_GAMMA_PDC = -0.004        # power temp. coefficient, 1/°C (typical c-Si)
_ETA_INV_NOM = 0.96        # nominal inverter efficiency
_TEMP_PARAMS = TEMPERATURE_MODEL_PARAMETERS["sapm"]["open_rack_glass_glass"]


def default_system() -> dict:
    """Assemble the `system` dict (PV spec + location) from config.yaml."""
    return load_config()["system"]


def build_modelchain(system: dict) -> ModelChain:
    """Build the PVWatts ModelChain shared by the PVGIS and KNMI paths.

    Same module/inverter/temperature parameters either way, so the two
    irradiance sources differ only in their input data — making the KNMI run a
    genuine cross-check of PVGIS. The inverter clips AC at inverter_ac_cap_kw.
    """
    loc = system["location"]
    pdc0_dc = system["capacity_kwp"] * 1000.0
    pac0 = system["inverter_ac_cap_kw"] * 1000.0
    pv_system = PVSystem(
        surface_tilt=system["tilt_deg"], surface_azimuth=system["azimuth_deg"],
        module_parameters={"pdc0": pdc0_dc, "gamma_pdc": _GAMMA_PDC},
        inverter_parameters={"pdc0": pac0 / _ETA_INV_NOM, "eta_inv_nom": _ETA_INV_NOM},
        temperature_model_parameters=_TEMP_PARAMS,
    )
    location = Location(loc["latitude"], loc["longitude"], tz=loc["tz"],
                        altitude=loc["altitude"], name=loc.get("name"))
    return ModelChain(
        pv_system, location,
        dc_model="pvwatts", ac_model="pvwatts",
        aoi_model="no_loss", spectral_model="no_loss", losses_model="no_loss",
        transposition_model="perez",
    )


def ac_to_kw(ac_w: pd.Series, system: dict) -> pd.Series:
    """Convert ModelChain AC (W) to kW and apply the config loss derate."""
    ac_kw = (ac_w / 1000.0) * (1.0 - system["losses_fraction"])
    ac_kw = ac_kw.clip(lower=0.0)
    ac_kw.name = "ac_kw"
    return ac_kw


def _pvgis_hourly_cached(lat: float, lon: float, year_start: int, year_end: int,
                         raddatabase: str, tilt: float, azimuth: float) -> pd.DataFrame:
    """Fetch PVGIS hourly POA data over a year span, caching into data/raw."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    tag = (f"pvgis_{lat}_{lon}_{year_start}-{year_end}_{raddatabase}_t{tilt}_a{azimuth}"
           .replace(".", "p"))
    cache = RAW_DIR / f"{tag}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)

    try:
        data, _ = get_pvgis_hourly(
            latitude=lat, longitude=lon, start=year_start, end=year_end,
            raddatabase=raddatabase, surface_tilt=tilt, surface_azimuth=azimuth,
            components=True, map_variables=True,
        )
    except Exception:
        # raddatabase may be unavailable for this site/version; let PVGIS choose.
        data, _ = get_pvgis_hourly(
            latitude=lat, longitude=lon, start=year_start, end=year_end,
            surface_tilt=tilt, surface_azimuth=azimuth,
            components=True, map_variables=True,
        )
    data.to_parquet(cache)
    return data


def _typical_year(series: pd.Series, reference_year: int) -> pd.Series:
    """Collapse a multi-year hourly series into one representative 8760 profile.

    Averages by (month, day, hour) so anomalously sunny/cloudy years wash out,
    then re-indexes onto a non-leap reference year (Feb 29 dropped) in UTC.
    """
    s = series[~((series.index.month == 2) & (series.index.day == 29))]
    typical = s.groupby([s.index.month, s.index.day, s.index.hour]).mean()
    ref_index = pd.date_range(f"{reference_year}-01-01 00:00", periods=len(typical),
                              freq="h", tz="UTC")
    return pd.Series(typical.to_numpy(), index=ref_index, name=series.name)


def generate_hourly(system: dict) -> pd.Series:
    """Hourly AC output (kW) for `system`, tz-aware Europe/Amsterdam.

    `system` must contain capacity_kwp, tilt_deg, azimuth_deg,
    inverter_ac_cap_kw, losses_fraction, and a nested `location`
    (latitude, longitude, altitude, tz, name).
    """
    irr = load_config()["irradiance"]
    loc = system["location"]
    tilt = system["tilt_deg"]
    azimuth = system["azimuth_deg"]

    year_start, year_end = irr["years"]
    raw = _pvgis_hourly_cached(
        lat=loc["latitude"], lon=loc["longitude"],
        year_start=year_start, year_end=year_end,
        raddatabase=irr["pvgis_radiation_database"], tilt=tilt, azimuth=azimuth,
    )

    # Build the POA weather frame ModelChain.run_model_from_poa expects (UTC;
    # we average over years in UTC and convert to local time at the end).
    poa_diffuse = raw["poa_sky_diffuse"] + raw["poa_ground_diffuse"]
    weather = pd.DataFrame({
        "poa_global": raw["poa_direct"] + poa_diffuse,
        "poa_direct": raw["poa_direct"],
        "poa_diffuse": poa_diffuse,
        "temp_air": raw["temp_air"],
        "wind_speed": raw["wind_speed"],
    }, index=raw.index)

    # PVGIS already transposed to POA, so run the chain from POA.
    mc = build_modelchain(system)
    mc.run_model_from_poa(weather)
    ac_kw = ac_to_kw(mc.results.ac, system)

    # Collapse the multi-year span into one representative 8760 profile, in
    # local time.
    typical = _typical_year(ac_kw, irr["reference_year"])
    return typical.tz_convert("Europe/Amsterdam")


if __name__ == "__main__":
    sys_spec = default_system()
    gen = generate_hourly(sys_spec)
    annual_kwh = float(gen.sum())                 # 1-hour steps -> kWh
    per_kwp = annual_kwh / sys_spec["capacity_kwp"]
    print(f"location : {sys_spec['location']['name']}")
    print(f"rows     : {len(gen)} (tz={gen.index.tz})")
    print(f"annual   : {annual_kwh:,.0f} kWh  ({per_kwp:,.0f} kWh/kWp)")
    lo, hi = 850, 950
    flag = "OK" if lo <= per_kwp <= hi else f"OUTSIDE {lo}-{hi} kWh/kWp — CHECK"
    print(f"sanity   : {flag}")
