"""Minimal boundary checks. Hits the cartomap cache in data/raw (downloads once)."""
from src.boundaries import load_boundaries


def test_provincie_count_and_crs():
    gdf = load_boundaries("provincie")
    assert len(gdf) == 12, f"expected 12 provinces, got {len(gdf)}"
    assert gdf.crs.to_epsg() == 4326


def test_schema_columns():
    gdf = load_boundaries("provincie")
    for col in ("area_id", "name", "geometry"):
        assert col in gdf.columns


def test_all_geometries_valid_after_load():
    # pc4 has the most invalid geometries at source; they must be repaired.
    gdf = load_boundaries("pc4")
    assert gdf.geometry.is_valid.all()
