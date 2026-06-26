"""Render the integrated result map to docs/index.html (GitHub Pages).

Reads data/processed/case_study_results.geoparquet (from src.run_case_study) and
builds a self-contained Folium/Leaflet map with:
  * a choropleth coloured by lost_eur_total (default view),
  * toggleable afname-status and teruglevering-status layers,
  * a distinct overlay + marker for the Utrecht connection-freeze area,
  * per-area tooltips (name, afname/teruglevering status, feed-in severity,
    curtailed kWh, lost euros/year),
  * a colour legend, a status legend, and a caption noting the curtailment
    ASSUMPTION and the congestion snapshot date.

Geometries are EPSG:4326 (required by Leaflet).
"""
from __future__ import annotations

from pathlib import Path

import branca.colormap as cm
import folium
import geopandas as gpd

from src.boundaries import load_boundaries

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "data" / "processed" / "case_study_results.geoparquet"
DOCS_DIR = ROOT / "docs"
OUTPUT_HTML = DOCS_DIR / "index.html"

# --- styling constants -----------------------------------------------------
MAP_CENTER = [52.1, 5.3]
MAP_ZOOM = 7
TILES = "cartodbpositron"
EURO_SCHEME = cm.linear.YlOrRd_09
FREEZE_AREA = "Utrecht"                 # structural connection-freeze anchor
SNAPSHOT_DATE = "2026-06-25"
STATUS_COLOURS = {
    "available": "#2ca25f",
    "limited": "#fec44f",
    "under_study": "#fe9929",
    "congested": "#de2d26",
}
TOOLTIP_FIELDS = ["name", "afname_status", "teruglevering_status",
                  "feedin_severity", "curtailed_kwh", "lost_eur_total"]
TOOLTIP_ALIASES = ["Area", "Afname status", "Teruglevering status",
                   "Feed-in severity (0-3)", "Curtailed kWh/yr", "Lost €/yr"]


def _tooltip() -> folium.GeoJsonTooltip:
    return folium.GeoJsonTooltip(fields=TOOLTIP_FIELDS, aliases=TOOLTIP_ALIASES, localize=True)


def _status_layer(gdf, column: str, name: str, show: bool) -> folium.GeoJson:
    def style(feature):
        return {"fillColor": STATUS_COLOURS.get(feature["properties"][column], "#cccccc"),
                "color": "black", "weight": 0.4, "fillOpacity": 0.7}
    return folium.GeoJson(data=gdf.__geo_interface__, name=name, show=show,
                          style_function=style, tooltip=_tooltip())


def _caption_html(max_eur: float) -> str:
    swatches = "".join(
        f'<span style="display:inline-block;width:12px;height:12px;background:{c};'
        f'margin:0 4px 0 10px;border:1px solid #555"></span>{s}'
        for s, c in STATUS_COLOURS.items())
    return f"""
    <div style="position:fixed;bottom:18px;left:12px;z-index:9999;max-width:430px;
                background:rgba(255,255,255,.92);padding:10px 12px;border:1px solid #999;
                border-radius:6px;font:12px/1.4 sans-serif;color:#222">
      <b>NL grid congestion × solar-curtailment cost</b><br>
      Choropleth = modelled <b>lost €/yr</b> for a representative rooftop PV system
      (0–{max_eur:.0f} €). Toggle the <i>Afname</i> / <i>Teruglevering</i> status
      layers (top-right). The <b>{FREEZE_AREA}</b> connection-freeze area is outlined in blue.<br>
      <span style="color:#b30000"><b>Curtailment is a documented modelling ASSUMPTION</b></span>
      (feed-in severity → curtailment), not a measured value — see methodology.<br>
      Status: {swatches}<br>
      Congestion snapshot: ACM register, captured {SNAPSHOT_DATE}. Placeholder/► [VERIFY] items remain.
    </div>"""


def build_map(results_path: Path = RESULTS) -> None:
    """Render the integrated euro-loss map to docs/index.html."""
    gdf = gpd.read_parquet(results_path).to_crs("EPSG:4326")
    gdf["curtailed_kwh"] = gdf["curtailed_kwh"].round(1)
    gdf["lost_eur_total"] = gdf["lost_eur_total"].round(2)
    gdf["feedin_severity"] = gdf["feedin_severity"].astype(int)

    max_eur = max(float(gdf["lost_eur_total"].max()), 1.0)
    colormap = EURO_SCHEME.scale(0, max_eur)
    colormap.caption = "Modelled lost €/year (curtailment, representative system)"

    m = folium.Map(location=MAP_CENTER, zoom_start=MAP_ZOOM, tiles=TILES)

    # default layer: lost-euro choropleth
    def euro_style(feature):
        return {"fillColor": colormap(feature["properties"]["lost_eur_total"]),
                "color": "black", "weight": 0.4, "fillOpacity": 0.75}
    folium.GeoJson(data=gdf.__geo_interface__, name="Lost €/year", show=True,
                   style_function=euro_style, tooltip=_tooltip()).add_to(m)

    # toggleable status layers
    _status_layer(gdf, "afname_status", "Afname status", show=False).add_to(m)
    _status_layer(gdf, "teruglevering_status", "Teruglevering status", show=False).add_to(m)

    # Utrecht connection-freeze overlay (the freeze is province-wide, so outline
    # the whole Utrecht province on top of the gemeente choropleth) + marker
    freeze = load_boundaries("provincie")
    freeze = freeze[freeze["name"] == FREEZE_AREA]
    if not freeze.empty:
        folium.GeoJson(
            data=freeze.__geo_interface__, name=f"{FREEZE_AREA} province freeze", show=True,
            style_function=lambda f: {"fillColor": "#08519c", "color": "#08306b",
                                      "weight": 3, "fillOpacity": 0.0},
        ).add_to(m)
        pt = freeze.geometry.representative_point().iloc[0]
        folium.Marker(
            [pt.y, pt.x], icon=folium.Icon(color="blue", icon="bolt", prefix="fa"),
            tooltip=f"{FREEZE_AREA}: structural connection freeze (afname congestion)",
        ).add_to(m)

    colormap.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    m.get_root().html.add_child(folium.Element(_caption_html(max_eur)))

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    m.save(str(OUTPUT_HTML))
    print(f"[build_map] wrote {OUTPUT_HTML.relative_to(ROOT)} "
          f"({OUTPUT_HTML.stat().st_size:,} bytes), {len(gdf)} areas, "
          f"lost €/yr range 0-{max_eur:.0f}")


def save_screenshot(results_path: Path = RESULTS,
                    out_path: Path = DOCS_DIR / "screenshot.png") -> None:
    """Render a static choropleth preview (PNG) of the same results for the README.

    Not the interactive Leaflet map — a faithful static render of lost €/yr by
    gemeente, with the Utrecht province freeze outlined and the anchors labelled.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    gdf = gpd.read_parquet(results_path).to_crs("EPSG:4326")
    fig, ax = plt.subplots(figsize=(7, 8))
    gdf.plot(column="lost_eur_total", cmap="YlOrRd", linewidth=0.15, edgecolor="grey",
             legend=True, legend_kwds={"label": "Modelled lost €/yr", "shrink": 0.6}, ax=ax)
    prov = load_boundaries("provincie")
    prov[prov["name"] == FREEZE_AREA].boundary.plot(ax=ax, color="#08519c", linewidth=1.8)
    for nm in ("Utrecht", "Borger-Odoorn"):
        row = gdf[gdf["name"] == nm]
        if not row.empty:
            p = row.geometry.representative_point().iloc[0]
            ax.annotate(nm, (p.x, p.y), fontsize=7, ha="center",
                        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="grey", alpha=0.85))
    ax.set_title("NL solar-curtailment cost by gemeente (lost €/yr) — static preview\n"
                 "interactive map with status toggles: docs/index.html", fontsize=10)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(out_path, dpi=130, bbox_inches="tight")
    plt.close(fig)
    print(f"[build_map] wrote {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    build_map()
    save_screenshot()
