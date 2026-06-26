# Methodology

How the integrated map turns Dutch grid-congestion status into an estimated
**cost of residential solar curtailment**. Read this alongside the headline
number on the map — several inputs are explicit assumptions, flagged below.

## The two-layer + bridge model

| Layer | Module | What it produces |
|---|---|---|
| **Spatial** | `src/boundaries.py`, `src/congestion.py` | Per-area afname (offtake) and teruglevering (feed-in) congestion status, normalised to `available / limited / under_study / congested`, and a feed-in severity 0–3. |
| **Bridge** | `src/bridge.py` | Maps feed-in severity → a curtailment scenario (an **assumption**, see below). |
| **Temporal** | `src/pv_model.py`, `src/curtailment.py` | Hourly PV generation for a representative system; peak-export-hour curtailment → lost kWh → lost euros. |
| **Integration** | `src/run_case_study.py`, `src/build_map.py` | Per-area results → `data/processed/case_study_results.geoparquet` → `docs/index.html`. |

## Spatial layer — congestion status

Status is derived from the **ACM congestion register** (the authoritative,
downloadable list aggregating all grid operators). Raw labels + the available
transport-capacity sign are normalised:

- `geen melding` → **available**
- `beperkt beschikbaar` → **limited**
- `vooraankondiging` / `congestieonderzoek` → **under_study**
- `transportschaarste` / `congestie`, **or a negative `beschikbare transportcapaciteit` (MVA deficit)** → **congested**

Feed-in severity = the ordinal of `teruglevering_status` (available 0 … congested 3).
Locations in the register are free text, so each row is geocoded to a boundary
area by province/gemeente name matching (a gemeente→province lookup via spatial
join). Areas with no record default to `available` (no announcement = capacity
available).

## Temporal layer — generation and curtailment

- **Generation** (`pv_model.py`): pvlib `ModelChain` (PVWatts) driven by PVGIS
  plane-of-array irradiance, multi-year (2010–2020) averaged into a representative
  8760-hour year for the configured system (3.5 kWp, 35° south, 3.0 kW inverter
  cap → clipping is modelled). Validated against PVGIS's own PV estimate (within
  ~1%) and cross-checked against KNMI station data (within ~2%).
- **Curtailment** (`curtailment.py`): on the sunniest days, peak-export hours
  above a threshold are curtailed (event duration capped per day). The curtailed
  energy is the lost kWh.

### The netted-vs-surplus euro split (key economic nuance)

Under **2026 full saldering (net metering)**, a curtailed kWh is worth:

- the **retail tariff** (~€0.30/kWh) if, over the year, it would have **netted**
  against household consumption, or
- the much lower **terugleververgoeding** (~€0.07/kWh) if it would have been
  **surplus** beyond annual consumption.

Only generation above annual consumption is true surplus. Curtailed kWh are split
by the annual surplus fraction and valued separately (`lost_eur_netted`,
`lost_eur_surplus`, `lost_eur_total`). With the default 3.5 kWp system
(~3,160 kWh/yr) and 3,500 kWh consumption there is **no annual surplus**, so the
surplus bucket is 0 — correct under annual netting, and it grows for larger
systems / lower consumption.

## The bridge — an explicit assumption (read this)

> `severity_to_curtailment()` links structural feed-in congestion to an
> **operational curtailment frequency as a documented modelling ASSUMPTION — not
> an empirically proven correlation.** The real driver of residential PV
> curtailment is local low-voltage / overvoltage constraints, which the regional
> congestion registers do not fully capture. Regional feed-in severity is used
> only as a transparent, adjustable *proxy*.

Higher severity scales the base curtailment scenario UP (config
`bridge.severity_scaling`, a future UI slider):

| feed-in severity | days curtailed | event hours | peak threshold |
|---|---|---|---|
| 0 available | none → no curtailment | 0 | 1.0× |
| 1 limited | 0.3× | 0.5× | 1.0× |
| 2 under_study | 0.6× | 0.75× | 0.9× |
| 3 congested | 1.0× | 1.0× | 0.8× |

Because this is an assumption, the headline euro figure should be read as a
scenario, ideally with a sensitivity sweep — not a point prediction.

## Data sources (with capture dates)

| Source | Used for | Access | Captured |
|---|---|---|---|
| **cartomap/nl** (`cartomap.github.io/nl/wgs84`) | province/gemeente/PC4 boundaries (EPSG:28992→4326) | open GeoJSON | on-demand, cached in `data/raw` (provincie/gemeente 2025, postcode4 2024) |
| **PVGIS** (`pvlib.iotools.get_pvgis_hourly`, SARAH3) | hourly POA irradiance / generation | open, no key | 2010–2020 window |
| **KNMI** (`daggegevens.knmi.nl/klimatologie/uurgegevens`, stn 260 De Bilt) | independent generation cross-check | open, no key | year 2019 |
| **ACM congestion register** (`acm.nl/.../digitale-gegevens-netbeheerders-congestiegebieden.xlsx`) | afname/teruglevering status per area | downloadable XLSX | **file 2026-06-25**, ACM publication 2025-06-04 |

The national capaciteitskaart (`capaciteitskaart.netbeheernederland.nl`) is a
vector-tile SPA (data via `data.partnersinenergie.nl`) with no clean API; the ACM
register is used instead.

## Outstanding `[VERIFY]` items

- capaciteitskaart **colour-legend exact strings** (not extractable from the SPA).
- Tariffs: `retail_eur_per_kwh` 0.30, `terugleververgoeding_eur_per_kwh` 0.07,
  `annual_consumption_kwh` 3500 — confirm against CBS/ACM/supplier.
- 2026 saldering status / 2027 abolition date.
- `losses_fraction` 0.235 (fleet-average derate; ~0.14 models an optimal system).
- `bridge.severity_scaling` factors — the central assumption.
- Anchor choice: **gemeente-level** Utrecht (city, inheriting the province-wide
  freeze) + **Borger-Odoorn** (Drenthe, rural high-solar) — [VERIFY] the rural pick.
- ~244 / 627 national congestion rows are substation-only text that did not geocode
  by name (defaults to available; needs a substation→location lookup).
