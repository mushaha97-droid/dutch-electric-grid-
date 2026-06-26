"""Congestion join checks: every geometry classified, zero unmatched, valid enum."""
from src.congestion import STATUS_ORDER, attach_to_geometry, feedin_severity_score, load_congestion

SNAP = "data/raw/congestion_snapshot_utrecht_2026-06-25.csv"


def test_clean_province_join():
    df = feedin_severity_score(load_congestion(SNAP))
    gdf = attach_to_geometry(df, level="provincie")
    assert len(gdf) == 12                                  # all provinces present
    assert gdf["afname_status"].notna().all()
    assert gdf["teruglevering_status"].notna().all()
    assert set(gdf["afname_status"]).issubset(STATUS_ORDER)
    assert gdf["feedin_severity"].between(0, 3).all()


def test_utrecht_is_congested():
    df = feedin_severity_score(load_congestion(SNAP))
    gdf = attach_to_geometry(df, level="provincie")
    utrecht = gdf.loc[gdf["name"] == "Utrecht"].iloc[0]
    assert utrecht["afname_status"] != "available"
    assert utrecht["teruglevering_status"] != "available"
