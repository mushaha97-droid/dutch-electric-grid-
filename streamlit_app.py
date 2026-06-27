"""Interactive dashboard for the NL grid-congestion × solar-curtailment model.

A live (Power BI-style) front-end over the same ``src/`` modules used by the
static pipeline: move the sidebar controls and the map, KPIs and charts
recompute. Deployable free on Streamlit Community Cloud.

Run locally:   streamlit run streamlit_app.py
"""
from __future__ import annotations

import json

import pandas as pd
import plotly.express as px
import streamlit as st

from src.bridge import severity_to_curtailment
from src.config import load_config
from src.congestion import attach_to_geometry, feedin_severity_score, load_congestion
from src.curtailment import apply_curtailment, detect_peak_export_hours
from src.pv_model import default_system, generate_hourly
from src.run_case_study import _ensure_national_snapshot

SNAPSHOT_DATE = "2026-06-25"
STATUS_COLOURS = {"available": "#2ca25f", "limited": "#fec44f",
                  "under_study": "#fe9929", "congested": "#de2d26"}

EXPLAINER = """
**In one line:** this map estimates how much money a typical household with solar
panels could lose each year because the local electricity grid is too full to
accept all the solar power those panels produce.

**⚡ What is "electricity grid congestion"?**
Think of the power grid like a network of roads. Every cable and substation can
only carry so much electricity at once. In much of the Netherlands those "roads"
are now full at busy moments — that's *congestion* (Dutch: *netcongestie* /
*transportschaarste*). It happens in two directions:
- **Afname (offtake)** — power you *take from* the grid (factories, heat pumps,
  EV charging). When this is full, new or larger connections can be refused —
  the "connection freeze" (e.g. the whole province of Utrecht).
- **Teruglevering / feed-in** — power you *send back into* the grid, which is
  exactly what rooftop solar does on a sunny day. When this is full, the grid
  can't absorb all the solar being pushed in.

**☀️ What is "solar curtailment"?**
On bright days, huge numbers of panels feed in at the same moment. If the local
grid can't take it, your inverter is automatically throttled or briefly switched
off. Your panels *could* have made more electricity, but it is "curtailed" —
thrown away. Every curtailed kilowatt-hour is energy, and money, you don't
receive. This dashboard converts that into an estimated **€ lost per year**.

**🗺️ How to read it.** Each area is shaded by the estimated euros lost per year
for one representative rooftop system — pale = little or none, deep red = the
most. Change the system, prices and assumptions in the sidebar; pick an area
lower down to see its details and which hours get curtailed.

**🚦 The congestion status of each area**
🟢 *available* — capacity free · 🟡 *limited* — getting tight ·
🟠 *under study* — operator is investigating congestion (early warning) ·
🔴 *congested* — grid is full, curtailment most likely.

> ⚠️ The euro figures rest on a transparent **assumption** about how often
> congestion actually leads to a household being curtailed — they show a
> realistic scenario, **not** a guaranteed bill.
"""


# --- cached heavy steps ----------------------------------------------------
@st.cache_data(show_spinner="Modelling hourly PV generation (PVGIS)…")
def cached_generation(capacity, tilt, azimuth, inv_cap, losses, lat, lon, alt, tz):
    system = {
        "capacity_kwp": capacity, "tilt_deg": tilt, "azimuth_deg": azimuth,
        "inverter_ac_cap_kw": inv_cap, "losses_fraction": losses,
        "location": {"latitude": lat, "longitude": lon, "altitude": alt, "tz": tz,
                     "name": "dashboard"},
    }
    return generate_hourly(system)


@st.cache_data(show_spinner="Loading congestion register + boundaries…")
def cached_congestion(level):
    df = feedin_severity_score(load_congestion(str(_ensure_national_snapshot())))
    return attach_to_geometry(df, level=level)


def compute_results(gen, cong, base_scenario, tariffs):
    """Attach curtailed kWh + euro losses to every area (grouped by severity)."""
    gdf = cong.copy()
    by_sev = {int(s): apply_curtailment(gen, severity_to_curtailment(int(s), base_scenario), tariffs)
              for s in sorted(gdf["feedin_severity"].unique())}
    gdf["curtailed_kwh"] = gdf["feedin_severity"].map(lambda s: by_sev[int(s)]["curtailed_kwh"]).round(1)
    gdf["lost_eur_netted"] = gdf["feedin_severity"].map(lambda s: by_sev[int(s)]["lost_eur_netted"]).round(2)
    gdf["lost_eur_surplus"] = gdf["feedin_severity"].map(lambda s: by_sev[int(s)]["lost_eur_surplus"]).round(2)
    gdf["lost_eur_total"] = gdf["feedin_severity"].map(lambda s: by_sev[int(s)]["lost_eur_total"]).round(2)
    return gdf, by_sev


# --- figures ---------------------------------------------------------------
def map_fig(gdf):
    g = gdf.reset_index(drop=True)
    gj = json.loads(g.to_json())
    fig = px.choropleth_map(
        g, geojson=gj, locations=g.index.astype(str), featureidkey="id",
        color="lost_eur_total", color_continuous_scale="YlOrRd",
        range_color=(0, max(float(g["lost_eur_total"].max()), 1.0)),
        hover_name="name",
        hover_data={"afname_status": True, "teruglevering_status": True,
                    "feedin_severity": True, "curtailed_kwh": ":.0f", "lost_eur_total": ":.2f"},
        map_style="carto-positron", center={"lat": 52.1, "lon": 5.3}, zoom=6,
        opacity=0.75, height=560, labels={"lost_eur_total": "Lost €/yr"},
    )
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    return fig


def bar_fig(gdf, n=15):
    top = gdf.sort_values("lost_eur_total", ascending=False).head(n)
    fig = px.bar(top, x="lost_eur_total", y="name", orientation="h",
                 color="lost_eur_total", color_continuous_scale="YlOrRd",
                 labels={"lost_eur_total": "Lost €/yr", "name": ""}, height=560)
    fig.update_layout(yaxis=dict(autorange="reversed"), margin=dict(l=0, r=0, t=10, b=0),
                      coloraxis_showscale=False)
    return fig


def profile_fig(gen, scenario):
    peaks = detect_peak_export_hours(gen, scenario)
    s = gen.rename("kw").reset_index()
    s.columns = ["time", "kw"]
    fig = px.line(s, x="time", y="kw", labels={"kw": "AC output (kW)", "time": ""}, height=300)
    fig.update_traces(line=dict(width=0.6, color="#888"))
    if len(peaks):
        p = gen.loc[peaks].rename("kw").reset_index()
        p.columns = ["time", "kw"]
        fig.add_scatter(x=p["time"], y=p["kw"], mode="markers",
                        marker=dict(size=4, color="#de2d26"), name="curtailed hours")
    fig.update_layout(margin=dict(l=0, r=0, t=10, b=0), showlegend=True)
    return fig


# --- app -------------------------------------------------------------------
def main():
    st.set_page_config(page_title="NL grid congestion × solar curtailment", layout="wide")
    cfg = load_config()
    sysd = default_system()
    loc = sysd["location"]
    t0 = cfg["tariffs"]
    base0 = cfg["curtailment_scenario"]

    st.title("⚡ NL grid congestion × solar-curtailment cost")
    st.caption("Move the controls — the map, KPIs and charts recompute live. "
               "Curtailment is a **documented assumption** (feed-in severity → curtailment), "
               f"not a measured value. Congestion snapshot: ACM register, {SNAPSHOT_DATE}.")

    with st.expander("📖 New here? What am I looking at? (plain-English explainer)", expanded=True):
        st.markdown(EXPLAINER)

    sb = st.sidebar
    sb.header("Controls")
    level = sb.radio("Map granularity", ["gemeente", "provincie"], horizontal=True,
                     help="Show the map by municipality (gemeente) or by province.")

    with sb.expander("PV system", expanded=True):
        capacity = st.slider("Capacity (kWp)", 1.0, 10.0, float(sysd["capacity_kwp"]), 0.5)
        tilt = st.slider("Tilt (°)", 0, 60, int(sysd["tilt_deg"]), 5)
        azimuth = st.slider("Azimuth (° ; 180 = south)", 90, 270, int(sysd["azimuth_deg"]), 15)
        inv_cap = st.slider("Inverter AC cap (kW)", 1.0, 10.0, float(sysd["inverter_ac_cap_kw"]), 0.5)
        losses = st.slider("System loss fraction", 0.0, 0.4, float(sysd["losses_fraction"]), 0.005)

    with sb.expander("Tariffs (2026 saldering)", expanded=True):
        retail = st.slider("Retail €/kWh", 0.10, 0.50, float(t0["retail_eur_per_kwh"]), 0.01)
        teruglever = st.slider("Terugleververgoeding €/kWh", 0.0, 0.30,
                               float(t0["terugleververgoeding_eur_per_kwh"]), 0.01)
        consumption = st.slider("Annual consumption (kWh)", 1000, 8000,
                                int(t0["annual_consumption_kwh"]), 250)

    with sb.expander("Curtailment scenario", expanded=False):
        thr = st.slider("Threshold (× system peak)", 0.3, 1.0, float(base0["threshold_pct_of_peak"]), 0.05)
        hpe = st.slider("Hours per event", 1, 8, int(base0["hours_per_event"]), 1)
        days = st.slider("Sunniest days/year", 0, 120, int(base0["sunniest_days_count"]), 5)

    base_scenario = {"threshold_pct_of_peak": thr, "hours_per_event": hpe, "sunniest_days_count": days}
    tariffs = {"retail_eur_per_kwh": retail, "terugleververgoeding_eur_per_kwh": teruglever,
               "annual_consumption_kwh": consumption}

    gen = cached_generation(capacity, tilt, azimuth, inv_cap, losses,
                            loc["latitude"], loc["longitude"], loc["altitude"], loc["tz"])
    cong = cached_congestion(level)
    gdf, _ = compute_results(gen, cong, base_scenario, tariffs)

    annual_kwh = float(gen.sum())
    n_congested = int((gdf["feedin_severity"] == 3).sum())
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Representative yield", f"{annual_kwh:,.0f} kWh/yr", f"{annual_kwh / capacity:,.0f} kWh/kWp")
    k2.metric(f"{level.title()}s feed-in congested", f"{n_congested}")
    k3.metric("Max modelled loss", f"€ {gdf['lost_eur_total'].max():,.0f}/yr")
    k4.metric("Areas with congestion",
              int(((gdf['afname_status'] != 'available') | (gdf['teruglevering_status'] != 'available')).sum()))

    left, right = st.columns([3, 2])
    left.subheader("Modelled lost €/year")
    left.caption("Deeper red = more money a typical solar home loses per year because "
                 "the grid can't accept its solar at peak times. Hover an area for its status and figures.")
    left.plotly_chart(map_fig(gdf), use_container_width=True)
    right.subheader(f"Top 15 {level}s by lost €")
    right.caption("Where the modelled annual loss is highest.")
    right.plotly_chart(bar_fig(gdf), use_container_width=True)

    st.divider()
    st.subheader("Drill into an area")
    names = gdf.sort_values("lost_eur_total", ascending=False)["name"].tolist()
    sel = st.selectbox("Area", names)
    row = gdf[gdf["name"] == sel].iloc[0]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Afname status", row["afname_status"])
    c2.metric("Teruglevering status", row["teruglevering_status"])
    c3.metric("Curtailed energy", f"{row['curtailed_kwh']:,.0f} kWh/yr")
    c4.metric("Lost euros", f"€ {row['lost_eur_total']:,.2f}/yr",
              help=f"netted € {row['lost_eur_netted']:.2f} + surplus € {row['lost_eur_surplus']:.2f}")
    st.caption(f"Hourly generation for the representative system — red dots are the "
               f"hours curtailed under {sel}'s feed-in severity ({int(row['feedin_severity'])}).")
    scenario_sel = severity_to_curtailment(int(row["feedin_severity"]), base_scenario)
    st.plotly_chart(profile_fig(gen, scenario_sel), use_container_width=True)


if __name__ == "__main__":
    main()
