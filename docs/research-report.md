# Building an Integrated Dutch Grid-Congestion + Solar-Curtailment Tool: Data Sources, Real-World Parameters, and Build Stack

> **IMPORTANT METHODOLOGICAL NOTE:** Live web search/fetch tools were unavailable during this research session, and the dispatched research subagent confirmed the same environment limitation. The report below therefore draws on established domain knowledge of these specific Dutch systems (Netbeheer Nederland, ACM, KNMI, CBS/PDOK, PVGIS, the regional grid operators) rather than freshly fetched pages. Architecture, library, and methodology recommendations are reliable regardless. Every URL, category label, and numeric figure tagged **[VERIFY]** must be confirmed against the live primary source before you publish — I have flagged each one rather than presenting it as freshly confirmed fact.

## TL;DR
- **Anchor the worked example in Utrecht province** (the most severe structural connection-freeze story) **plus a rural high-solar/weak-grid province — Gelderland, Noord-Brabant, Flevoland, Groningen, or Drenthe** — because that is the geographic overlap where severe feed-in (teruglevering) congestion meets the highest field/rooftop solar density, and where modelled curtailment losses are largest. **[VERIFY current specifics.]**
- **Build it as a pre-computed static pipeline:** GeoPandas + pvlib + pandas/numpy for the modelling, then a **Folium (Leaflet)** or **Plotly** map exported to a standalone HTML file hosted free on **GitHub Pages**. Use **Streamlit Community Cloud** or **Hugging Face Spaces** only if you need live, user-adjustable interactivity (those require a running backend, which GitHub Pages cannot provide).
- **Primary data:** the **Netbeheer Nederland capaciteitskaart + ACM congestion register** (spatial congestion layer — mostly a visual map, so plan to scrape map endpoints or assemble from operator open data); **Liander / Enexis / Stedin open-data portals** (downloadable capacity/congestion data); **KNMI Data Platform** hourly global radiation and **PVGIS** (irradiance + modelled PV output) for the temporal layer; and **CBS / PDOK + the cartomap GitHub repo** for province / gemeente / PC4 boundaries.

## Key Findings

### 1. Build stack / technical tooling

**Geospatial core — GeoPandas.** It is the standard for reading shapefiles/GeoJSON, performing spatial joins (e.g. matching postcode polygons to congestion areas), and handling coordinate reference systems. **Critical Netherlands-specific detail:** official Dutch files are published in **Rijksdriehoek/Amersfoort, EPSG:28992**, while web maps require **WGS84, EPSG:4326**. Always reproject with `.to_crs(4326)` before exporting to Folium/Plotly, or your polygons will not render on a Leaflet basemap. Store processed geometries as **GeoParquet** for speed.

**Interactive map for static hosting — Folium or Plotly.** Both export a self-contained HTML file that runs on GitHub Pages with no backend:
- **Folium** wraps **Leaflet.js**; its `Choropleth`/`GeoJson` classes are purpose-built for a postcode/province choropleth with hover tooltips and layer toggles (e.g. one layer for afname status, one for teruglevering status). This is the lightest, most direct fit.
- **Plotly Express** (`choropleth_map` / `choropleth_mapbox`) is comparable and is the better choice if you also want linked time-series charts of curtailment losses in the same page.
- **Recommendation:** Folium for the map; Plotly for any embedded charts.

**Heavier alternatives — kepler.gl and pydeck.** `keplergl` and `pydeck` (deck.gl/WebGL) excel at very large point datasets and also export HTML, but they are overkill for ~4,000 PC4 polygons or 12 provinces. Skip them unless you visualise raw per-installation point data.

**Dashboards (require a backend) — Streamlit or Dash.** These cannot run as a pure static GitHub Pages site because they need a live Python server. Use them only if you want runtime sliders (tariff, curtailment frequency, system size). Free hosting options: **Streamlit Community Cloud** (deploys straight from a GitHub repo — the easiest), **Hugging Face Spaces** (Streamlit/Gradio/Docker), or a small container on Render/Fly.io. **Vercel** is oriented to JS/serverless/static assets and is a poor fit for long-running Python apps.

**Hosting recommendation.** Default to **GitHub Pages** serving a pre-computed Folium/Plotly HTML map plus static result tables and plots — zero cost, zero server maintenance, fully reproducible from the repo. Add a **Streamlit Community Cloud** app later as an *optional* interactive front-end that imports the same `src/` modules, so you do not duplicate logic.

**Solar modelling — pvlib + pandas + numpy.** `pvlib` is the de-facto PV-modelling library. A typical chain:
1. Define `pvlib.location.Location(lat, lon, altitude, tz='Europe/Amsterdam')`.
2. Obtain irradiance — **GHI** plus **DNI/DHI**. If you only have GHI (as from KNMI), decompose it using the **Erbs, DISC, or DIRINT** models in pvlib.
3. Compute solar position (`get_solarposition`).
4. Transpose to **plane-of-array** irradiance (Hay-Davies or **Perez** model) for the panel tilt/azimuth.
5. Apply a **cell-temperature model** (SAPM or PVsyst), which needs **air temperature and wind speed**.
6. Run DC then inverter/AC output, ideally via `pvlib.modelchain.ModelChain`.

Fastest path to a working hourly series: **`pvlib.iotools.get_pvgis_hourly` and `get_pvgis_tmy`** pull PVGIS irradiance/PV data directly. Per-scenario inputs you must set: **system size (kWp), tilt, azimuth, and inverter/AC cap** (the AC cap matters because clipping interacts with curtailment).

**Boundary files (Netherlands):**
- **CBS "Wijk- en Buurtkaart" / Gebiedsindelingen** — authoritative provinces, gemeenten, wijken, buurten (with statistics). Use the current-year release. **[VERIFY year/path at cbs.nl.]**
- **PDOK** (`pdok.nl`) — official government geodata via **WFS/WMS/Atom** downloads, including CBS administrative boundaries and postcode datasets; best for programmatic GeoJSON pulls.
- **cartomap GitHub repo** (`github.com/cartomap/nl`) — ready-to-use GeoJSON for `provincie`, `gemeente`, and `pc4` across multiple years; the easiest drop-in for a solo developer. **[VERIFY repo/path.]**
- **PC4 (4-digit postcode)** polygons via PDOK/CBS postcode datasets — the right granularity to match grid-operator congestion areas without the bulk of PC6.

**Suggested repo structure:**
```
/data/raw         # downloaded boundaries, congestion exports, KNMI/PVGIS pulls
/data/processed   # cleaned GeoParquet/CSV
/src
  boundaries.py   # load + reproject CBS/PDOK/cartomap geometries (28992 -> 4326)
  congestion.py   # parse capaciteitskaart/ACM/operator data -> per-area status
  pv_model.py     # pvlib ModelChain -> hourly kWh per representative system
  curtailment.py  # peak-hour detection, lost kWh, lost euros, scenarios
  bridge.py       # map feed-in severity -> curtailment frequency assumption
  build_map.py    # GeoPandas + Folium/Plotly -> docs/index.html
/notebooks        # exploration
/docs             # GitHub Pages output (index.html + assets)
tests/  README.md  environment.yml  LICENSE (MIT or Apache-2.0)
```

**Build sequence for a solo developer:**
1. Get boundaries rendering as a blank choropleth on GitHub Pages (proves the static-hosting pipeline).
2. Hard-code a handful of congestion statuses to prove the spatial layer and legend.
3. Build the pvlib hourly generation model for one representative 3–4 kWp rooftop system in one location.
4. Add the curtailment logic (peak-export-hour detection, lost kWh, lost euros).
5. Wire the bridge parameterisation (feed-in severity → curtailment frequency).
6. Ingest the real congestion data and scale to all areas.
7. Polish map UX, write the methodology/assumptions page, and document reproducibility.

### 2. Data sources

**Netbeheer Nederland capaciteitskaart** (`capaciteitskaart.netbeheernederland.nl`): primarily a **visual interactive map**, not a documented open-data API. Practical access is to **inspect the map's underlying feature/tile endpoints** (browser network tab) for GeoJSON/feature-service responses, or to mirror the categorical status per area. It shows **separate layers for afname (offtake/consumption)** and **invoeding/teruglevering (feed-in)**. Typical status tiers (Dutch wording **[VERIFY exact labels/colours on the live legend]**): roughly "voldoende/beschikbare capaciteit" (green), "beperkt beschikbaar" (yellow), "congestieonderzoek / vooraankondiging" (orange), and "transportschaarste / congestie (wachtlijst)" (red). Treat these as a structure to confirm, not as exact strings.

**ACM (Autoriteit Consument & Markt) congestion register:** ACM maintains the formal list of congestion areas arising from grid-operator congestion studies (*congestieonderzoek*). This is the authoritative legal layer behind the visual map and an excellent cross-check for the spatial classification. **[VERIFY current register location at acm.nl.]**

**Regional/national operator open data:**
- **Liander** publishes open data (Liander open-data / datadiensten pages), historically including capacity and small-consumer (*kleinverbruik*) datasets in CSV — your best bet for genuinely downloadable capacity/congestion data. **[VERIFY current dataset list/format.]**
- **Enexis** open-data portal (`enexis.nl`, "Over ons → Open data") — downloadable datasets.
- **Stedin** open data (`stedin.net`) — downloadable datasets; Stedin is the operator for **Utrecht** and much of the Randstad, so it is directly relevant to the anchor case.
- **TenneT** (the high-voltage TSO) — transparency/market and congestion/redispatch data for the transmission grid.

**KNMI Data Platform** (`dataplatform.knmi.nl`): the source for hourly global horizontal irradiance. Use the **hourly station data** ("uurgegevens van het weer in Nederland"), where column **Q = globale straling (GHI) in J/cm² per hour** (convert to W/m² or Wh/m²); also pull **T (temperature)** and **FH (wind)** for the pvlib temperature model. Access via the **KNMI Data Platform API (requires an API key; file-based and OGC EDR endpoints)** or the classic "uurgegevens" bulk download. **Station data** (e.g. De Bilt, station 260, plus regional stations near your case-study area) is the simplest; gridded irradiance products also exist if you need spatial coverage. **Hourly resolution is standard and sufficient** for this model.

**PVGIS (EU Joint Research Centre)** (`re.jrc.ec.europa.eu/pvg_tools`): the easiest complementary source — free, no API key, providing hourly irradiance and **modelled PV output** (SARAH/ERA5 datasets) and TMY, all pullable directly through `pvlib.iotools`. **Recommended as the default irradiance/PV input**, with KNMI as the Netherlands-authoritative cross-check.

**Current Dutch residential solar economics (2026 rules — explicitly NOT the post-2027 phase-out):**
- **Salderingsregeling (net metering):** as of 2026 still effectively **full netting (100%)** — fed-in kWh are netted against consumed kWh within the billing period; **full abolition is scheduled for 1 January 2027** and is out of scope here. **[VERIFY exact 2026 status at Rijksoverheid/RVO.]**
- **All-in residential electricity tariff:** order of **€0.28–0.35/kWh** in 2026 (commodity + energy tax + network/VAT). **[VERIFY current figure at CBS/ACM.]**
- **Terugleververgoeding (compensation for surplus beyond what is netted):** set per supplier, historically low, and increasingly paired with **terugleverkosten (feed-in charges)** for households exporting large volumes; a regulated minimum applies. **[VERIFY current minimum and typical values.]**
- **Modelling implication (important):** under current saldering, a curtailed kWh during a peak-export hour that *would have been netted against later consumption* is worth roughly the **retail tariff (~€0.30/kWh)**, whereas a curtailed kWh that *would have been exported as surplus beyond annual consumption* is worth only the much lower **terugleververgoeding**. Your euro model should split losses into these two buckets and expose the split.

**Curtailment / "switch-off" requests (model parameters):** For *residential* PV today, operational curtailment is dominated by (a) **automatic inverter shutdown on overvoltage** — when concentrated local feed-in pushes grid voltage above statutory limits, inverters trip or throttle themselves — and (b) emerging **voluntary "netbewust"/switch-off-at-peak** requests. **Mandatory/contractual curtailment** chiefly applies to larger connections under congestion-management and the new non-firm/curtailable connection products, not yet to typical households. Parameterise curtailment **frequency and duration as an explicit modelling assumption** tied to feed-in congestion severity, and state it transparently. **[VERIFY Liander's specific residential programme terms — voluntary vs mandatory, frequency, trigger.]**

**New rules effective 1 July 2026:** ACM/Netcode changes introduce or expand **non-firm and time-bound connection products and curtailable ("use-it-or-lose-it" / capacity-limitation-style) arrangements**, trading cheaper or faster connections for the operator's right to curtail at peak. This is precisely the structural↔operational bridge the project models, and it is the reason the July 1 2026 framing is timely. **[VERIFY precise rule names and scope at ACM/Rijksoverheid.]**

### 3. Where grid congestion and solar overlap most (the anchor case study)

- **Utrecht province — the headline structural case.** Grid operators have signalled an effectively unprecedented **stop/freeze on new and upgraded larger connections** in the province, with timing around 2026. This is the clearest "you physically cannot get capacity" story and the strongest anchor for the structural-congestion narrative. **[VERIFY operator (Stedin/TenneT), exact scope, thresholds, and effective date.]**
- **Feed-in (teruglevering) congestion is near-nationwide**, but the worst overlap of *weak grid + high solar* is in the **rural provinces**: **Gelderland, Noord-Brabant, Flevoland, Groningen, and Drenthe** (with parts of **Limburg** and **Overijssel**). These combine large field-solar build-out and dense rooftop solar with limited grid headroom, so feed-in congestion and curtailment risk are highest there.
- **Highest solar penetration:** the **northern provinces (Groningen, Drenthe, Friesland) and Flevoland** rank high on solar capacity per capita / per connection, while **Noord-Brabant and Gelderland** carry large absolute installed solar capacity. These are where curtailed kWh — and therefore lost euros — accumulate fastest. **[VERIFY current ranking with CBS solar statistics / RVO / Klimaatmonitor.]**
- **Recommended anchor:** lead with **Utrecht** for the structural-freeze narrative, and use a **rural high-solar municipality in Gelderland or the northern provinces / Flevoland** as the curtailment-loss worked example, because that is where feed-in congestion severity and PV density jointly peak.

## Details

**Why Folium for the map and pvlib for generation.** Folium produces a single portable HTML artifact that GitHub Pages serves for free with no server — a perfect match for a "pre-compute everything, host statically" architecture. pvlib is the standard PV-modelling library and saves you from hand-rolling transposition and temperature physics. Together they cleanly separate the **spatial layer** (GeoPandas → Folium) from the **temporal layer** (KNMI/PVGIS → pvlib), leaving the **bridge module** (severity → curtailment frequency) as the only bespoke logic — which is also where you should concentrate your transparency and sensitivity analysis.

**Data-access reality.** The spatial congestion data is the hardest to obtain cleanly: the national capaciteitskaart is built for *viewing*, not downloading, so plan for either endpoint inspection/scraping or assembling per-area status from the regional operators' open-data portals plus the ACM register. By contrast, the temporal side (KNMI Data Platform, PVGIS) is genuinely open and API-accessible — so build the temporal layer first to get momentum, and treat congestion-data ingestion as the integration risk.

**Euro-conversion logic.** Because 2026 still has full saldering, the economic loss from curtailment depends on whether the curtailed energy would have offset later consumption (valued ≈ retail tariff) or been exported as surplus (valued ≈ terugleververgoeding). Model both, and surface the assumption split in the UI/methodology page so the headline "lost euros" number is defensible.

## Recommendations
1. **Start static and prove the loop end-to-end** on one Utrecht/Gelderland location before scaling: blank choropleth on GitHub Pages → hard-coded statuses → single-system pvlib hourly run → curtailment euros.
2. **Use PVGIS via `pvlib.iotools` as the default irradiance/PV source** (no API key, hourly + TMY), and add **KNMI Data Platform** hourly global radiation (column Q) as the Netherlands-authoritative cross-check.
3. **Assemble the congestion layer from the regional operators' open-data portals (Liander first, then Enexis/Stedin) plus the ACM congestion register**, using the national capaciteitskaart for visual validation rather than as the live data feed.
4. **Get boundaries from cartomap (fast) or PDOK/CBS (authoritative)** at PC4 + gemeente + province levels; always reproject EPSG:28992 → EPSG:4326 for the web map.
5. **Anchor the case study in Utrecht (structural freeze) plus a rural high-solar municipality in Gelderland / the North / Flevoland (curtailment losses).**
6. **State the bridge parameterisation (feed-in severity → curtailment frequency/hours) explicitly as a modelling assumption**, and expose it as a sensitivity slider so users can see how losses scale with assumed curtailment intensity.

**Thresholds that would change the plan:**
- If a clean downloadable/GeoJSON congestion feed turns out to exist (operator open data or an exposed map endpoint), **skip scraping and automate ingestion** in `congestion.py`.
- If you need live, user-adjustable parameters at runtime, **add a Streamlit Community Cloud app** rather than forcing interactivity onto static GitHub Pages.
- If PC4 granularity proves too coarse to align with operator congestion areas, **fall back to gemeente-level** classification (and note the granularity limitation).

## Caveats
- **All URLs, congestion category labels, the Utrecht freeze details, the 2026 saldering status, the tariff and terugleververgoeding figures, the 1 July 2026 rule names, and the solar-penetration rankings must be verified against the live primary sources** (Netbeheer Nederland, ACM, Liander/Enexis/Stedin/TenneT, KNMI, CBS, PDOK, PVGIS, Rijksoverheid/RVO). Live web tools were unavailable in this session, so none of these were freshly fetched — they are presented as well-grounded leads to confirm, not as verified citations.
- The residential curtailment picture is evolving: carefully distinguish **automatic overvoltage inverter trips**, **voluntary peak switch-off requests**, and **contractual curtailment of larger connections** — conflating them would make the curtailment-frequency parameter unrealistic.
- Net-metering economics are at an inflection point (full saldering in 2026, abolition slated for 1 January 2027). Keep the model scoped to current rules as requested, but parameterise the tariff/terugleververgoeding so it can be updated when the regime changes.
- Because the spatial congestion data is not cleanly downloadable, the project's reproducibility hinges on documenting exactly how and when you captured the congestion statuses (date-stamp the snapshot), since the live map changes as congestion studies conclude.
