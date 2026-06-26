"""Spatial layer: turn a congestion snapshot into a tidy, geocoded table joined
to our boundaries.

Status normalisation (raw Dutch labels + available-capacity sign -> enum):
    available    : "geen melding" / no congestion announced
    limited      : "beperkt beschikbaar" (capacity limited but no formal study)
    under_study  : "vooraankondiging" / "congestieonderzoek" (announced/being studied)
    congested    : "transportschaarste" / "congestie", OR a negative
                   beschikbare transportcapaciteit (an actual MVA deficit)

The snapshot's locations are free text (gemeente names, substation descriptions,
"Provincie X"), so we geocode each row to a boundary area by matching province
and gemeente names (a gemeente->province lookup is built by a spatial join of
gemeente representative points within province polygons). Areas with no
congestion record default to `available` / severity 0 — absence of a congestion
announcement means capacity is available.
"""
from __future__ import annotations

from functools import lru_cache

import geopandas as gpd
import pandas as pd

from src.boundaries import load_boundaries

# Ordinal status enum (also the feed-in severity scale 0..3).
STATUS_ORDER = {"available": 0, "limited": 1, "under_study": 2, "congested": 3}

_RAW_AVAILABLE = {"geen melding", "", "nan", "none"}
_RAW_LIMITED = {"beperkt beschikbaar", "beperkt"}
_RAW_UNDER_STUDY = {"vooraankondiging", "congestieonderzoek", "onderzoek", "under_study"}
_RAW_CONGESTED = {"transportschaarste", "congestie", "congested"}


def _normalise_status(raw, beschikbare_mva=None) -> str:
    """Map a raw status label (+ available-capacity sign) to the enum."""
    r = str(raw).strip().lower()
    if r in _RAW_AVAILABLE:
        return "available"
    if beschikbare_mva is not None and pd.notna(beschikbare_mva) and float(beschikbare_mva) < 0:
        return "congested"
    if r in _RAW_CONGESTED:
        return "congested"
    if r in _RAW_UNDER_STUDY:
        return "under_study"
    if r in _RAW_LIMITED:
        return "limited"
    return "available"


def load_congestion(snapshot_path: str) -> pd.DataFrame:
    """Read a congestion snapshot CSV -> tidy DataFrame with normalised statuses.

    Returns columns: area_id, afname_status, teruglevering_status, capture_date
    (plus `area` free text and `beschikbare_transportcap_mva` for downstream use).
    """
    raw = pd.read_csv(snapshot_path)
    besch = raw.get("beschikbare_transportcap_mva", pd.Series([None] * len(raw)))

    area_id = raw.get("intern_id", pd.Series(raw.index.astype(str))).astype(str)
    area_id = area_id.where(area_id.str.strip().ne(""), raw.index.astype(str))

    return pd.DataFrame({
        "area_id": area_id.values,
        "area": raw.get("area", "").astype(str).values,
        "afname_status": [_normalise_status(s, b) for s, b in zip(raw["afname_status"], besch)],
        "teruglevering_status": [_normalise_status(s, b) for s, b in zip(raw["teruglevering_status"], besch)],
        "beschikbare_transportcap_mva": besch.values,
        "capture_date": raw.get("capture_date", pd.NA),
    })


def feedin_severity_score(df: pd.DataFrame) -> pd.DataFrame:
    """Add `feedin_severity` (ordinal 0..3) derived from teruglevering_status.

    Mapping (feeds the Phase-4 bridge): available=0, limited=1, under_study=2,
    congested=3.
    """
    out = df.copy()
    out["feedin_severity"] = out["teruglevering_status"].map(STATUS_ORDER).astype("Int64").fillna(0).astype(int)
    return out


@lru_cache(maxsize=4)
def _gemeente_to_province() -> tuple:
    """Build a (gemeente_name -> province_name) lookup via spatial join."""
    gem = load_boundaries("gemeente")
    prov = load_boundaries("provincie")
    pts = gem.copy()
    pts["geometry"] = gem.geometry.representative_point()
    joined = gpd.sjoin(pts, prov[["name", "geometry"]].rename(columns={"name": "prov"}),
                       predicate="within")
    return tuple(sorted(zip(joined["name"], joined["prov"])))


@lru_cache(maxsize=4)
def _province_to_gemeenten() -> tuple:
    """Inverse lookup: (province_name -> tuple of gemeente names)."""
    inv: dict[str, list[str]] = {}
    for gem, prov in _gemeente_to_province():
        inv.setdefault(prov, []).append(gem)
    return tuple((p, tuple(gs)) for p, gs in inv.items())


def _targets(text: str, level: str, area_sorted: list[str], gem2prov: dict,
             gem_sorted: list[str], prov2gems: dict, prov_sorted: list[str]) -> list[str]:
    """Geocode free text to one or more boundary area names at `level`.

    province level -> a single province (direct name, else via gemeente).
    gemeente level -> a province-wide mention ("Provincie X") expands to ALL
    gemeenten in X (so e.g. Utrecht's province-wide freeze reaches every Utrecht
    gemeente); otherwise the named gemeente(s) in the text (longest match wins).
    """
    t = str(text).lower()
    if level == "provincie":
        for p in area_sorted:                       # direct province mention
            if p.lower() in t:
                return [p]
        for g in gem_sorted:                        # via gemeente -> province
            if g.lower() in t:
                return [gem2prov[g]]
        return []
    # gemeente level: expand a province-wide mention to all its gemeenten
    for p in prov_sorted:
        if ("provincie " + p).lower() in t or t.strip() == p.lower():
            return list(prov2gems[p])
    hits = [a for a in area_sorted if a.lower() in t]
    return hits[:3]


def _worst(statuses) -> str:
    """Most severe status in a group (by STATUS_ORDER)."""
    return max(statuses, key=lambda s: STATUS_ORDER.get(s, 0))


def attach_to_geometry(df: pd.DataFrame, level: str = "provincie") -> gpd.GeoDataFrame:
    """Join congestion statuses + feed-in severity onto every boundary geometry.

    Every geometry at `level` receives afname_status, teruglevering_status and
    feedin_severity; areas with no congestion record default to available / 0.
    Prints matched vs unmatched congestion rows (unmatched must be 0).
    """
    if "feedin_severity" not in df.columns:
        df = feedin_severity_score(df)

    boundaries = load_boundaries(level)
    gem2prov = dict(_gemeente_to_province())
    prov2gems = {p: list(gs) for p, gs in _province_to_gemeenten()}
    area_sorted = sorted(boundaries["name"].tolist(), key=len, reverse=True)
    gem_sorted = sorted(gem2prov, key=len, reverse=True)
    prov_sorted = sorted(prov2gems, key=len, reverse=True)

    # geocode each row to one or more boundary areas (a row may be unmatched)
    records, matched = [], 0
    for _, r in df.iterrows():
        tg = _targets(f"{r['area']} | {r['area_id']}", level,
                      area_sorted, gem2prov, gem_sorted, prov2gems, prov_sorted)
        if tg:
            matched += 1
        for name in tg:
            records.append((name, r["afname_status"], r["teruglevering_status"],
                            int(r["feedin_severity"]), r.get("capture_date")))
    unmatched = len(df) - matched

    keyed = pd.DataFrame(records, columns=["join_name", "afname_status",
                                           "teruglevering_status", "feedin_severity", "capture_date"])
    agg = (keyed.groupby("join_name")
           .agg(afname_status=("afname_status", _worst),
                teruglevering_status=("teruglevering_status", _worst),
                feedin_severity=("feedin_severity", "max"),
                capture_date=("capture_date", "first"))
           .reset_index()) if len(keyed) else keyed

    merged = boundaries.merge(agg, left_on="name", right_on="join_name", how="left")
    merged["afname_status"] = merged["afname_status"].fillna("available")
    merged["teruglevering_status"] = merged["teruglevering_status"].fillna("available")
    merged["feedin_severity"] = merged["feedin_severity"].fillna(0).astype(int)
    merged = merged.drop(columns=["join_name"])

    n_congested = int(((merged["afname_status"] != "available") |
                       (merged["teruglevering_status"] != "available")).sum())
    print(f"[congestion] level={level}: {len(df)} congestion rows -> "
          f"matched {matched}, unmatched {unmatched}; "
          f"geometries classified {len(merged)}/{len(boundaries)} "
          f"(with congestion: {n_congested}, default available: {len(merged) - n_congested})")
    return merged


if __name__ == "__main__":
    snap = "data/raw/congestion_snapshot_utrecht_2026-06-25.csv"
    df = feedin_severity_score(load_congestion(snap))
    gdf = attach_to_geometry(df, level="provincie")
    cong = gdf[(gdf["afname_status"] != "available") | (gdf["teruglevering_status"] != "available")]
    print(cong[["area_id", "name", "afname_status", "teruglevering_status", "feedin_severity"]]
          .to_string(index=False))
