"""Load and reproject NL administrative boundaries (provincie / gemeente / pc4).

Source: the **cartomap/nl** project (https://github.com/cartomap/nl), which
publishes simplified CBS/PDOK boundaries to GitHub Pages. URL pattern (verified
against the repo README + gh-pages branch on 2026-06-25):

    https://cartomap.github.io/nl/<projection>/<region>_<year>.<format>
    e.g. https://cartomap.github.io/nl/wgs84/gemeente_2025.geojson

Notes on what was VERIFIED (do not assume — these were checked live):
- cartomap names PC4 polygons ``postcode4`` (not ``pc4``).
- The ``wgs84/`` files are already EPSG:4326; we still reproject defensively so
  this module is correct even if the source projection ever changes.
- provincie/gemeente publish up to 2026; ``postcode4`` only up to 2024 — hence
  the per-level default years below.
- Schema: provincie/gemeente carry ``statcode`` (stable id, e.g. "PV20",
  "GM0014") + ``statnaam`` (name). ``postcode4`` carries only ``postcode``.

If cartomap ever stops resolving, the documented fallback is PDOK
(service.pdok.nl CBS Gebiedsindelingen WFS) — see docs/research-report.md.

CRITICAL GOTCHA: official Dutch geodata is EPSG:28992 (Rijksdriehoek); web maps
need EPSG:4326 (WGS84). Every GeoDataFrame returned here is in 4326.
"""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import requests
from shapely.geometry import MultiPolygon

WGS84 = "EPSG:4326"

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
_BASE_URL = "https://cartomap.github.io/nl/wgs84/{region}_{year}.geojson"

# Map our level names -> (cartomap region name, default year).
# Defaults pick the latest *complete* release per level.
_LEVELS: dict[str, tuple[str, int]] = {
    "provincie": ("provincie", 2025),
    "gemeente": ("gemeente", 2025),
    "pc4": ("postcode4", 2024),
}


def _download(region: str, year: int) -> Path:
    """Fetch the cartomap GeoJSON into data/raw (cached) and return its path."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dst = RAW_DIR / f"{region}_{year}.geojson"
    if dst.exists() and dst.stat().st_size > 0:
        return dst
    url = _BASE_URL.format(region=region, year=year)
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    dst.write_bytes(resp.content)
    return dst


def _to_polygonal(geom):
    """Keep only polygonal parts of a geometry.

    ``make_valid`` can turn a self-intersecting polygon into a
    GeometryCollection (polygon + stray lines/points). Leaflet/GeoJsonTooltip
    don't handle GeometryCollections, so we strip non-polygon parts and return
    a Polygon/MultiPolygon (or None if nothing polygonal survives).
    """
    if geom is None or geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = []
    for g in getattr(geom, "geoms", []):
        if g.geom_type == "Polygon":
            parts.append(g)
        elif g.geom_type == "MultiPolygon":
            parts.extend(g.geoms)
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _clean_geometries(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, int, int]:
    """Drop null/empty geoms and repair invalid ones.

    Returns (cleaned_gdf, n_repaired, n_dropped). ``make_valid`` cannot fix a
    missing geometry, so rows with null/empty geometry are dropped (a polygon-
    less area is useless for a choropleth) and reported separately. Repaired
    geometries are coerced back to Polygon/MultiPolygon.
    """
    null_or_empty = gdf.geometry.isna() | gdf.geometry.is_empty
    n_dropped = int(null_or_empty.sum())
    if n_dropped:
        gdf = gdf.loc[~null_or_empty].copy()

    invalid = ~gdf.geometry.is_valid
    n_repaired = int(invalid.sum())
    if n_repaired:
        geom_col = gdf.geometry.name
        repaired = gdf.loc[invalid, geom_col].make_valid().apply(_to_polygonal)
        gdf.loc[invalid, geom_col] = repaired
        # _to_polygonal may yield None if nothing polygonal survived; drop those.
        emptied = gdf.geometry.isna() | gdf.geometry.is_empty
        if emptied.any():
            n_dropped += int(emptied.sum())
            gdf = gdf.loc[~emptied].copy()
    return gdf, n_repaired, n_dropped


def load_boundaries(level: str, year: int | None = None) -> gpd.GeoDataFrame:
    """Load NL boundaries for `level` as a GeoDataFrame in EPSG:4326.

    Parameters
    ----------
    level : {"provincie", "gemeente", "pc4"}
    year  : optional override; defaults to the latest complete year per level.

    Returns
    -------
    GeoDataFrame with columns:
        area_id  : str   stable identifier (statcode, or 4-digit postcode)
        name     : str   human-readable name where available (postcode itself for pc4)
        level    : str   the requested level
        geometry : valid geometry in EPSG:4326
    """
    if level not in _LEVELS:
        raise ValueError(f"Unknown level {level!r}; expected one of {list(_LEVELS)}")
    region, default_year = _LEVELS[level]
    year = default_year if year is None else year

    path = _download(region, year)
    gdf = gpd.read_file(path)

    # Always reproject to WGS84 (no-op for cartomap wgs84, but keeps the
    # EPSG:28992 -> 4326 contract regardless of source).
    if gdf.crs is None:
        gdf = gdf.set_crs(WGS84)
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(WGS84)

    gdf, n_repaired, n_dropped = _clean_geometries(gdf)

    # Normalise to a clean (area_id, name) schema.
    if "statcode" in gdf.columns:                     # provincie / gemeente
        area_id = gdf["statcode"].astype(str)
        name = gdf.get("statnaam", area_id).astype(str)
    elif "postcode" in gdf.columns:                   # postcode4
        area_id = gdf["postcode"].astype(str).str.zfill(4)
        name = area_id                                # no separate name for PC4
    else:
        raise KeyError(f"Unexpected schema for {level}: columns={list(gdf.columns)}")

    out = gpd.GeoDataFrame(
        {"area_id": area_id.values, "name": name.values, "level": level},
        geometry=gdf.geometry.values,
        crs=WGS84,
    )

    print(
        f"[boundaries] {level} ({region}_{year}): {len(out)} features, "
        f"CRS={out.crs.to_string()}, repaired {n_repaired} invalid, "
        f"dropped {n_dropped} null/empty"
    )
    return out


def summarize() -> None:
    """Load every level and print a feature-count + repair summary."""
    print("NL boundary summary (cartomap/nl, EPSG:4326)")
    print("-" * 52)
    for level in _LEVELS:
        gdf = load_boundaries(level)
        assert gdf.crs.to_epsg() == 4326, f"{level} not in EPSG:4326"


if __name__ == "__main__":
    summarize()
