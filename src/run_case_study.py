"""Anchor case study: wire the whole pipeline together in one command.

Per area (gemeente level — a province-wide congestion entry is expanded to all
its gemeenten, so Utrecht's freeze reaches every Utrecht gemeente):
  1. congestion + feed-in severity            (src.congestion)
  2. severity -> curtailment scenario          (src.bridge)
  3. hourly generation, representative system  (src.pv_model)
  4. lost kWh + two-bucket lost euros          (src.curtailment)
  5. assemble per-area results GeoDataFrame
  6. save to data/processed/case_study_results.geoparquet

Anchors (research report; [VERIFY] final choice):
  * Utrecht  — the structural connection-FREEZE narrative (afname congestion
    province-wide since 2022).
  * Borger-Odoorn (Drenthe) — a rural, high-solar-park gemeente with congested
    feed-in (teruglevering) — the curtailment-loss worked example.

Generation uses the single representative system from config (sited at the
config location), so per-area lost euros differ via the feed-in-severity ->
curtailment ASSUMPTION (see src/bridge.py, docs/methodology.md).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.bridge import severity_to_curtailment
from src.config import load_config
from src.congestion import attach_to_geometry, feedin_severity_score, load_congestion
from src.curtailment import apply_curtailment
from src.pv_model import default_system, generate_hourly

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
CAPTURE_DATE = "2026-06-25"
NATIONAL_SNAPSHOT = RAW / f"congestion_snapshot_national_{CAPTURE_DATE}.csv"
ACM_XLSX = RAW / f"acm_congestiegebieden_{CAPTURE_DATE}.xlsx"
RESULTS = PROCESSED / "case_study_results.geoparquet"

LEVEL = "gemeente"
# Utrecht (city gemeente) inherits the province-wide structural freeze; Borger-Odoorn
# (Drenthe) is a rural, high-solar-park gemeente with congested feed-in. [VERIFY]
ANCHORS = ["Utrecht", "Borger-Odoorn"]


ACM_URL = "https://www.acm.nl/system/files/documents/digitale-gegevens-netbeheerders-congestiegebieden.xlsx"


def _ensure_acm_xlsx() -> Path:
    """Download the ACM congestion register XLSX if it isn't cached locally."""
    if ACM_XLSX.exists() and ACM_XLSX.stat().st_size > 0:
        return ACM_XLSX
    import requests
    RAW.mkdir(parents=True, exist_ok=True)
    resp = requests.get(ACM_URL, headers={"User-Agent": "nl-grid-congestion"}, timeout=120)
    resp.raise_for_status()
    ACM_XLSX.write_bytes(resp.content)
    return ACM_XLSX


def _ensure_national_snapshot() -> Path:
    """Derive the national province snapshot CSV from the ACM register if absent."""
    if NATIONAL_SNAPSHOT.exists():
        return NATIONAL_SNAPSHOT
    va = pd.read_excel(_ensure_acm_xlsx(), sheet_name="Vooraankondiging", header=0)
    c = va.columns
    nb, iid, loc, eind, richting, besch = c[2], c[3], c[5], c[7], c[11], c[14]
    afn = lambda r: "vooraankondiging" if str(r).strip() in ("Afname", "Beide") else "geen melding"
    ter = lambda r: "vooraankondiging" if str(r).strip() in ("Opwek", "Beide") else "geen melding"
    pd.DataFrame({
        "netbeheerder": va[nb], "area": va[loc].fillna("").astype(str),
        "intern_id": va[iid].fillna("").astype(str), "richting": va[richting],
        "afname_status": va[richting].map(afn), "teruglevering_status": va[richting].map(ter),
        "beschikbare_transportcap_mva": va[besch], "verwachte_einddatum": va[eind],
        "capture_date": CAPTURE_DATE,
    }).to_csv(NATIONAL_SNAPSHOT, index=False, encoding="utf-8")
    return NATIONAL_SNAPSHOT


def run() -> "geopandas.GeoDataFrame":
    cfg = load_config()
    base = cfg["curtailment_scenario"]

    # 1. congestion + severity, attached to every province geometry
    gdf = attach_to_geometry(
        feedin_severity_score(load_congestion(str(_ensure_national_snapshot()))),
        level=LEVEL,
    )

    # 3. one representative generation series (config system)
    gen = generate_hourly(default_system())

    # 2 + 4. per severity tier -> scenario -> curtailment (cache by severity)
    cache: dict[int, dict] = {}
    def losses_for(sev: int) -> dict:
        if sev not in cache:
            cache[sev] = apply_curtailment(gen, severity_to_curtailment(sev, base, cfg))
        return cache[sev]

    res = gdf["feedin_severity"].map(lambda s: losses_for(int(s)))
    gdf["curtailed_kwh"] = [r["curtailed_kwh"] for r in res]
    gdf["lost_eur_netted"] = [r["lost_eur_netted"] for r in res]
    gdf["lost_eur_surplus"] = [r["lost_eur_surplus"] for r in res]
    gdf["lost_eur_total"] = [r["lost_eur_total"] for r in res]

    cols = ["area_id", "name", "afname_status", "teruglevering_status", "feedin_severity",
            "curtailed_kwh", "lost_eur_netted", "lost_eur_surplus", "lost_eur_total",
            "geometry"]
    gdf = gdf[cols]

    # 6. save results
    PROCESSED.mkdir(parents=True, exist_ok=True)
    gdf.to_parquet(RESULTS)
    return gdf


def _summary(gdf) -> None:
    print(f"\nsaved: {RESULTS.relative_to(ROOT)}  ({len(gdf)} areas)")
    print("\nAnchor case study — side by side")
    print("=" * 72)
    show = ["name", "afname_status", "teruglevering_status", "feedin_severity",
            "curtailed_kwh", "lost_eur_total"]
    anchors = gdf[gdf["name"].isin(ANCHORS)].set_index("name").loc[ANCHORS].reset_index()
    for _, r in anchors.iterrows():
        tag = "structural freeze" if r["name"] == "Utrecht" else "rural high-solar"
        print(f"\n[{r['name']}]  ({tag})")
        print(f"  afname status        : {r['afname_status']}")
        print(f"  teruglevering status : {r['teruglevering_status']}")
        print(f"  feed-in severity     : {r['feedin_severity']}")
        print(f"  curtailed energy     : {r['curtailed_kwh']:.1f} kWh/yr")
        print(f"  lost euros (total)   : EUR {r['lost_eur_total']:.2f}/yr")
    print("=" * 72)
    print("(generation = one representative system; lost euros scale with the "
          "feed-in-severity → curtailment assumption.)")


if __name__ == "__main__":
    _summary(run())
