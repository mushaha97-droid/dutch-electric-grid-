# NL Grid Congestion × Solar Curtailment

An open-source tool that connects **Dutch grid-congestion status** to the
estimated **cost of residential solar curtailment**, framed around the NL grid
rules taking effect **1 July 2026**.

It produces a **pre-computed static map** (Folium/Leaflet → `docs/`) hosted free
on GitHub Pages — no live backend. A Streamlit front-end may be added later as an
optional extra.

## 🔗 Live

- **Interactive map (GitHub Pages):** https://mushaha97-droid.github.io/dutch-electric-grid-/
- **Live dashboard (Streamlit):** _deploy via share.streamlit.io and paste the `https://…streamlit.app` link here_

## What it does

Two layers and a bridge (full detail in [`docs/methodology.md`](docs/methodology.md)):

- **Spatial layer** (`boundaries.py`, `congestion.py`) — classify each NL area by
  *afname* (offtake) and *teruglevering* (feed-in) congestion status from the ACM
  register, normalised to `available / limited / under_study / congested` with a
  feed-in severity 0–3.
- **Temporal layer** (`pv_model.py`, `curtailment.py`) — model hourly residential
  PV generation (pvlib + PVGIS, KNMI cross-check), detect peak-export hours, and
  compute lost kWh and a **two-bucket** euro loss (netted ≈ retail vs surplus ≈
  terugleververgoeding, under 2026 full saldering).
- **Bridge** (`bridge.py`) — map feed-in severity to an assumed curtailment
  scenario. **An explicit, documented, adjustable assumption — not a claimed
  empirical correlation.**

## View the map

Build locally (`python -m src.build_map`) and open
[`docs/index.html`](docs/index.html). Once `/docs` is committed and GitHub Pages
is enabled (Settings → Pages → Deploy from a branch → `main` / `/docs`):

```
https://<your-github-username>.github.io/nl-grid-congestion/
```

The map shows a choropleth of **modelled lost €/year**, with toggleable
**afname** and **teruglevering** status layers (top-right), a distinct overlay +
marker for the **Utrecht connection-freeze** area, per-area tooltips, a legend,
and a caption noting the curtailment assumption and the congestion snapshot date.

![Static preview of the curtailment-cost map](docs/screenshot.png)

*Static preview (`python -m src.build_map` writes it to `docs/screenshot.png`).
The interactive `docs/index.html` adds the afname/teruglevering toggle, the
Utrecht freeze overlay, and per-area tooltips.*

## Reproduce

```bash
conda env create -f environment.yml      # one-time
conda activate nl-grid-congestion

python -m src.boundaries      # NL boundaries -> EPSG:4326 (cached in data/raw)
python -m src.pv_model        # representative hourly generation (PVGIS, ~902 kWh/kWp)
python -m src.knmi            # optional: KNMI cross-check (~+2% vs PVGIS)
python -m src.congestion      # ACM snapshot -> per-area status + feed-in severity
python -m src.bridge          # severity -> curtailment scenario sweep
python -m src.run_case_study  # full pipeline -> data/processed/case_study_results.geoparquet
python -m src.build_map       # integrated map -> docs/index.html
pytest                        # test suite
```

The data spike behind the congestion source is in
[`notebooks/congestion_spike.ipynb`](notebooks/congestion_spike.ipynb).

## Interactive dashboard (Streamlit)

A live, Power BI-style front-end over the same `src/` modules — sidebar sliders
for the PV system, tariffs and curtailment scenario; an interactive map, KPI
tiles, a top-areas bar chart, and an hourly generation profile with the curtailed
hours highlighted. Everything recomputes as you move the controls.

```bash
streamlit run streamlit_app.py        # opens http://localhost:8501
```

**Deploy free on Streamlit Community Cloud:** push this repo to GitHub →
[share.streamlit.io](https://share.streamlit.io) → pick the repo → main file
`streamlit_app.py` (it installs from `requirements.txt`). The app auto-downloads
the boundaries/PVGIS/ACM data it needs on first run, so no data files need committing.

## Critical gotcha

Official Dutch geodata is in **EPSG:28992** (Rijksdriehoek). Web maps need
**EPSG:4326** (WGS84). Geometries are always reprojected to 4326 before export.

## Project layout

```
config/config.yaml   tariffs, system specs, curtailment + bridge params (no hard-coding)
data/raw             cached boundaries, ACM register + snapshots, PVGIS/KNMI pulls
data/processed       case_study_results.geoparquet
src/  boundaries.py congestion.py pv_model.py knmi.py curtailment.py bridge.py
      run_case_study.py build_map.py config.py
docs/ index.html  methodology.md  research-report.md
notebooks/  congestion_spike.ipynb       tests/  smoke + join + config tests
```

## Caveats (read before citing any number)

- **The headline euro figure rests on an assumption.** Feed-in severity →
  curtailment frequency is a transparent modelling *proxy* (`bridge.severity_scaling`),
  not a measured relationship. Treat outputs as a scenario, not a prediction.
- **Generation uses one representative system** (3.5 kWp, 35° south); per-area
  lost euros differ via severity, not local irradiance.
- **`losses_fraction = 0.235`** is a fleet-average derate (set ~0.14 for an
  optimal system); raw PVGIS-validated yield for the spec is ~1000 kWh/kWp.
- **Congestion is gemeente-level**, with province-wide register entries (e.g.
  Utrecht's freeze) expanded to all their gemeenten; ~244/627 national rows are
  substation-only text that doesn't geocode by name (defaults to available).
  Anchors: **Utrecht** (freeze) + **Borger-Odoorn** (rural high-solar) [VERIFY].
- **Snapshot dated 2026-06-25** (ACM register, publication 2025-06-04); congestion
  changes as studies conclude.
- Numerous **`[VERIFY]`** figures/labels remain — see
  [`docs/methodology.md`](docs/methodology.md), [`docs/research-report.md`](docs/research-report.md),
  and `config/config.yaml` (tariffs, saldering status, colour-legend strings).

## Configuration

All tariffs, system specs, and curtailment/bridge assumptions live in
[`config/config.yaml`](config/config.yaml) — nothing economic is hard-coded.

## License

[MIT](LICENSE).
