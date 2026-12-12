import "maplibre-gl/dist/maplibre-gl.css";
import "./style.css";

import { H3HexagonLayer } from "@deck.gl/geo-layers";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { cellToLatLng } from "h3-js";
import maplibregl from "maplibre-gl";

import { type RampName, type Theme, RAMPS, cssGradient, interpolate, rampColors } from "./colors";
import { type Dataset, type RegionLevelName, loadDataset } from "./data";
import { escapeHtml, indicatorValue, migrationText, pct, population, score100, signed } from "./format";
import { type RankKind, type RankRow, rank } from "./rankings";
import {
  type SearchEntry,
  aggregate,
  buildSearchIndex,
  mainCell,
  search as searchIndex,
  unitCells,
  unitMean,
  unitPopulation,
} from "./regions";
import { Scorer, type Scores } from "./score";

type View = "haven" | "change" | "confidence" | "migration";
type Period = "today" | "2050";
type Units = "cells" | "regions";

interface RegionSel {
  level: RegionLevelName;
  id: number;
}

interface State {
  view: View;
  period: Period;
  scenario: string;
  preset: string; // preset id or "custom"
  weights: Record<string, number>;
  adaptive: number;
  rank: RankKind;
  units: Units;
  selected: number | null;
  region: RegionSel | null;
  theme: Theme;
}

const THEME_LABELS: Record<string, string> = {
  heat: "Heat stress",
  comfort: "Thermal comfort",
  cold: "Cold",
  water: "Water",
  extremes: "Heavy rain",
  coast: "Coastal flooding",
  fire: "Fire",
  food: "Food production",
  pressure: "Crowding",
};

const VIEW_HINTS: Record<View, string> = {
  haven:
    "Higher = more liveable climate (0–100, relative to all inhabited land today and in 2050).",
  change:
    "How the Haven score moves from today to 2041–2060. Red = less liveable, blue = more liveable.",
  confidence:
    "Share of the 8 climate models that agree on the direction of the change in Haven score.",
  migration:
    "Observed net migration 2000–2019 (people moving in minus moving out, per 1,000 residents per year; Niva et al. 2023). Not a projection.",
};

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`missing element ${sel}`);
  return el;
};

function initialTheme(): Theme {
  const stored = localStorage.getItem("haven-theme");
  if (stored === "light" || stored === "dark") return stored;
  return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function readHash(ds: Dataset): Partial<State> {
  const p = new URLSearchParams(location.hash.slice(1));
  const out: Partial<State> = {};
  const v = p.get("view");
  if (v === "haven" || v === "change" || v === "confidence" || v === "migration") out.view = v;
  const u = p.get("u");
  if (u === "cells" || u === "regions") out.units = u;
  const r = p.get("r");
  if (r) {
    const [lv, id] = r.split(":");
    const i = Number(id);
    if ((lv === "adm1" || lv === "adm2") && Number.isInteger(i) && i >= 0 && i < ds.levels[lv].ptr.length - 1) {
      out.region = { level: lv, id: i };
    }
  }
  const t = p.get("t");
  if (t === "today" || t === "2050") out.period = t;
  const s = p.get("s");
  if (s && s in ds.scen) out.scenario = s;
  const pr = p.get("p");
  if (pr && pr in ds.manifest.presets) out.preset = pr;
  const c = p.get("cell");
  if (c) {
    const i = ds.cells.indexOf(c);
    if (i >= 0) out.selected = i;
  }
  return out;
}

function writeHash(st: State, ds: Dataset): void {
  const p = new URLSearchParams({ view: st.view, t: st.period, s: st.scenario });
  if (st.preset !== "custom") p.set("p", st.preset);
  if (st.units !== "regions") p.set("u", st.units);
  if (st.region) p.set("r", `${st.region.level}:${st.region.id}`);
  else if (st.selected !== null) p.set("cell", ds.cells[st.selected]);
  history.replaceState(null, "", `#${p.toString()}`);
}

function quantile(values: Float32Array[], q: number[]): number[] {
  const all: number[] = [];
  for (const arr of values) for (const v of arr) if (v === v) all.push(v);
  all.sort((a, b) => a - b);
  return q.map((x) => all[Math.min(all.length - 1, Math.floor(x * all.length))] ?? 0);
}

async function main(): Promise<void> {
  const ds = await loadDataset(`${import.meta.env.BASE_URL}data/`);
  const scorer = new Scorer(ds);
  const m = ds.manifest;
  const n = ds.cells.length;

  const st: State = {
    view: "haven",
    period: "2050",
    scenario: m.scenarios[0].id,
    preset: m.default_preset,
    weights: { ...m.presets[m.default_preset].weights },
    adaptive: 0,
    rank: "regions",
    units: "regions",
    selected: null,
    region: null,
    theme: initialTheme(),
    ...readHash(ds),
  };
  if (st.preset !== "custom") st.weights = { ...m.presets[st.preset].weights };

  let scores: Scores = scorer.score(st.scenario, st.weights, st.adaptive);
  const colors = new Uint8Array(n * 4);
  let colorVersion = 0;
  let legendDomain: [number, number] = [0, 1];

  // ---------- map ----------
  const map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: { countries: { type: "geojson", data: ds.countries } },
      layers: [
        { id: "bg", type: "background", paint: { "background-color": RAMPS[st.theme].background } },
        { id: "land", type: "fill", source: "countries", paint: { "fill-color": RAMPS[st.theme].land } },
        {
          id: "borders",
          type: "line",
          source: "countries",
          paint: { "line-color": RAMPS[st.theme].border, "line-width": 0.6, "line-opacity": 0.8 },
        },
      ],
    },
    center: [12, 28],
    zoom: window.innerWidth < 700 ? 0.6 : 1.4,
    minZoom: 0.3,
    maxZoom: 7,
    renderWorldCopies: false,
    attributionControl: {
      compact: true,
      customAttribution: '<a href="about.html#sources">Data sources &amp; licences</a>',
    },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
  const overlay = new MapboxOverlay({ interleaved: true, layers: [] });
  map.addControl(overlay);

  // Plain array: deck.gl resolves `object` only for arrays, not typed arrays. The handlers use
  // the picked index, which equals the cell index.
  const indices: number[] = Array.from({ length: n }, (_, i) => i);
  const tooltip = $("#tooltip");

  const adm1 = ds.levels.adm1;
  const nAdm1 = adm1.ptr.length - 1;
  const regionColors = new Uint8Array(nAdm1 * 4);
  let regionValues: Float32Array = new Float32Array(nAdm1);

  let agreeCache: { s: string; v: Float32Array } | null = null;
  function agreement(): Float32Array {
    if (!agreeCache || agreeCache.s !== st.scenario) {
      agreeCache = { s: st.scenario, v: ds.scen[st.scenario].unit("change_agree") };
    }
    return agreeCache.v;
  }

  const pop2050 = (): Float32Array => ds.scen[st.scenario].raw("population_2050") as Float32Array;

  /** Cell values of the current view and the population that weights them in regions. */
  function viewValues(): { values: Float32Array; pop: Float32Array } {
    if (st.view === "migration") return { values: ds.migration, pop: ds.population };
    if (st.view === "change") return { values: scores.change, pop: pop2050() };
    if (st.view === "confidence") return { values: agreement(), pop: pop2050() };
    return st.period === "today"
      ? { values: scores.havenToday, pop: ds.population }
      : { values: scores.haven, pop: pop2050() };
  }

  function valueFor(c: number): number {
    return viewValues().values[c];
  }

  function rampFor(view: View): RampName {
    if (view === "haven") return "haven";
    if (view === "change") return "diverging";
    if (view === "migration") return "migration";
    return "confidence";
  }

  function paint(values: Float32Array, out: Uint8Array, stops: readonly string[], ramp: RampName): void {
    const [lo, hi] = legendDomain;
    for (let i = 0; i < values.length; i++) {
      const v = values[i];
      const o = i * 4;
      if (!(v === v)) {
        out[o] = out[o + 1] = out[o + 2] = 128;
        out[o + 3] = 60;
        continue;
      }
      let t = (v - lo) / (hi - lo);
      if (ramp === "migration") {
        // Symmetric log scale: most places sit near zero, a few receive or lose very many people.
        const k = Math.max(Math.abs(lo), Math.abs(hi));
        t = 0.5 + (0.5 * Math.sign(v) * Math.log1p(Math.abs(v))) / Math.log1p(k);
      }
      const [r, g, b] = interpolate(stops, t);
      out[o] = r;
      out[o + 1] = g;
      out[o + 2] = b;
      out[o + 3] = 235;
    }
  }

  function recolor(): void {
    const ramp = rampFor(st.view);
    const { values, pop } = viewValues();
    if (st.view === "haven") {
      // Shared domain for today and 2050 so the toggle shows real change.
      const [lo, hi] = quantile([scores.havenToday, scores.haven], [0.01, 0.99]);
      legendDomain = [lo, hi];
    } else if (st.view === "change" || st.view === "migration") {
      const [lo, hi] = quantile([values], [0.02, 0.98]);
      const r = Math.max(Math.abs(lo), Math.abs(hi), 1e-6);
      legendDomain = [-r, r];
    } else {
      legendDomain = [0.5, 1];
    }
    const stops = rampColors(st.theme, ramp);
    paint(values, colors, stops, ramp);
    regionValues = aggregate(adm1, values, pop);
    paint(regionValues, regionColors, stops, ramp);
    colorVersion++;
    renderLegend(ramp);
    renderLayers();
  }

  function selectedCells(): number[] {
    if (st.region) return unitCells(ds.levels[st.region.level], st.region.id);
    return [];
  }

  function renderLayers(): void {
    const sel = st.region ? null : st.selected;
    const analog = sel !== null ? ds.scen[st.scenario].raw("analog")[sel] : -1;
    const highlight = [sel, analog].filter((x): x is number => x !== null && x >= 0);
    const ink: [number, number, number] = st.theme === "dark" ? [255, 255, 255] : [25, 25, 25];
    const members = selectedCells();
    const layers: unknown[] = [];
    if (st.units === "cells") {
      layers.push(
        new H3HexagonLayer<number>({
          // Interleaved with MapLibre: drawn beneath the country borders.
          ...({ beforeId: "borders" } as object),
          id: "hex",
          data: indices,
          getHexagon: (i: number) => ds.cells[i],
          getFillColor: (i: number) => [colors[i * 4], colors[i * 4 + 1], colors[i * 4 + 2], colors[i * 4 + 3]],
          extruded: false,
          stroked: false,
          filled: true,
          pickable: true,
          coverage: 1,
          updateTriggers: { getFillColor: colorVersion },
          onHover: ({ index, x, y }) => showTooltip(index >= 0 ? { cell: index } : undefined, x, y),
          onClick: ({ index }) => {
            if (index >= 0) select(index, false);
          },
        }),
      );
    } else {
      layers.push(
        new GeoJsonLayer({
          ...({ beforeId: "borders" } as object),
          id: "adm1",
          data: ds.adm1Geo,
          filled: true,
          stroked: true,
          getFillColor: (f: GeoJSON.Feature) => {
            const r = (f.properties as { r: number }).r;
            return [regionColors[r * 4], regionColors[r * 4 + 1], regionColors[r * 4 + 2], regionColors[r * 4 + 3]];
          },
          getLineColor: st.theme === "dark" ? [20, 20, 20, 160] : [255, 255, 255, 170],
          lineWidthUnits: "pixels",
          getLineWidth: 0.5,
          pickable: true,
          updateTriggers: { getFillColor: colorVersion, getLineColor: st.theme },
          onHover: ({ object, x, y }) =>
            showTooltip(object ? { region: (object as GeoJSON.Feature).properties?.r as number } : undefined, x, y),
          onClick: ({ object }) => {
            if (object) selectRegion({ level: "adm1", id: (object as GeoJSON.Feature).properties?.r as number }, false);
          },
        }),
      );
    }
    if (st.region && st.units === "regions") {
      // Region mode: outline the ADM1 unit itself (the parent region for a district) and mark a
      // district, whose outline is not shipped, at the cell holding most of its people.
      const r = st.region;
      const adm1 = r.level === "adm1" ? r.id : ds.adm2Parent[r.id];
      const outline = (ds.adm1Geo.features as GeoJSON.Feature[]).filter((f) => (f.properties as { r: number }).r === adm1);
      layers.push(
        new GeoJsonLayer({
          id: "adm1-selected",
          data: outline,
          filled: false,
          stroked: true,
          getLineColor: ink,
          lineWidthUnits: "pixels",
          getLineWidth: 2.5,
          updateTriggers: { getLineColor: st.theme },
        }),
      );
      if (r.level === "adm2") {
        const c = mainCell(ds.levels.adm2, r.id, ds.population);
        if (c >= 0) {
          layers.push(
            new ScatterplotLayer<number>({
              id: "adm2-marker",
              data: [c],
              getPosition: (i: number) => {
                const [lat, lng] = cellToLatLng(ds.cells[i]);
                return [lng, lat];
              },
              filled: true,
              stroked: true,
              radiusUnits: "pixels",
              getRadius: 7,
              getFillColor: st.theme === "dark" ? [25, 25, 25] : [255, 255, 255],
              lineWidthUnits: "pixels",
              getLineWidth: 3,
              getLineColor: ink,
              updateTriggers: { getLineColor: st.theme, getFillColor: st.theme },
            }),
          );
        }
      }
    } else if (members.length) {
      layers.push(
        new H3HexagonLayer<number>({
          id: "region-cells",
          data: members,
          getHexagon: (i: number) => ds.cells[i],
          filled: false,
          stroked: true,
          extruded: false,
          getLineColor: ink,
          lineWidthUnits: "pixels",
          getLineWidth: 1.5,
          updateTriggers: { getLineColor: st.theme },
        }),
      );
    }
    layers.push(
      new H3HexagonLayer<number>({
        id: "highlight",
        data: highlight,
        getHexagon: (i: number) => ds.cells[i],
        filled: false,
        stroked: true,
        extruded: false,
        getLineColor: (i: number) => (i === sel ? ink : [244, 114, 48]),
        lineWidthUnits: "pixels",
        getLineWidth: 2.5,
        updateTriggers: { getLineColor: [sel, st.theme] },
      }),
      // Fixed-size rings so the selection (and its analogue, orange) is visible at any zoom.
      new ScatterplotLayer<number>({
        id: "highlight-ring",
        data: highlight,
        getPosition: (i: number) => {
          const [lat, lng] = cellToLatLng(ds.cells[i]);
          return [lng, lat];
        },
        filled: false,
        stroked: true,
        radiusUnits: "pixels",
        getRadius: 9,
        lineWidthUnits: "pixels",
        getLineWidth: 2.5,
        getLineColor: (i: number) => (i === sel ? ink : [244, 114, 48]),
        updateTriggers: { getLineColor: [sel, st.theme] },
      }),
    );
    overlay.setProps({ layers: layers as never });
  }

  function cellName(c: number): string {
    const place = ds.lookup.places[ds.place[c]].replace(/, $/, "");
    // Without a named place within 150 km, use the region name ("Region · Country" in the lookup).
    return place.startsWith("—") ? ds.lookup.regions[ds.region[c]].split(" · ")[0] : `Near ${place}`;
  }

  function regionLabel(r: RegionSel): { name: string; sub: string } {
    const l = ds.levels[r.level];
    const country = ds.lookup.region_countries[l.country[r.id]] ?? "";
    let sub = country;
    if (r.level === "adm2") {
      const p = ds.adm2Parent[r.id];
      if (p >= 0) sub = `${ds.levels.adm1.names[p]} · ${country}`;
    }
    return { name: l.names[r.id], sub };
  }

  function valueLabel(v: number): string {
    if (st.view === "change") return `Change ${signed(v * 100, 0)} points`;
    if (st.view === "confidence") return `${pct(v)} of models agree`;
    if (st.view === "migration") return `Net migration ${migrationText(v)}`;
    return `Haven ${score100(v)} / 100`;
  }

  function showTooltip(t: { cell?: number; region?: number } | undefined, x: number, y: number): void {
    if (!t) {
      tooltip.hidden = true;
      return;
    }
    if (t.region !== undefined) {
      const { name, sub } = regionLabel({ level: "adm1", id: t.region });
      tooltip.innerHTML = `<strong>${escapeHtml(name)}</strong><br>${escapeHtml(sub)}<br>${valueLabel(regionValues[t.region])}`;
    } else if (t.cell !== undefined) {
      const c = t.cell;
      tooltip.innerHTML = `<strong>${escapeHtml(cellName(c))}</strong><br>${escapeHtml(ds.lookup.countries[ds.country[c]])}<br>${valueLabel(valueFor(c))}`;
    }
    tooltip.style.left = `${x + 14}px`;
    tooltip.style.top = `${y + 14}px`;
    tooltip.hidden = false;
  }

  // ---------- legend ----------
  function renderLegend(ramp: RampName): void {
    const stops = rampColors(st.theme, ramp);
    const [lo, hi] = legendDomain;
    let left: string;
    let right: string;
    let mid = "";
    let title: string;
    if (ramp === "haven") {
      title = `Haven score, ${st.period === "today" ? m.baseline_period : `${m.future_period}, ${scenLabel()}`}`;
      left = `${score100(lo)} less liveable`;
      right = `${score100(hi)} more liveable`;
    } else if (ramp === "diverging") {
      title = `Change in Haven score to ${m.future_period}, ${scenLabel()}`;
      left = `${signed(lo * 100, 0)} worse`;
      mid = "0";
      right = `${signed(hi * 100, 0)} better`;
    } else if (ramp === "migration") {
      title = "Net migration 2000–2019, per 1,000 residents per year";
      left = `${signed(lo, 0)} people leave`;
      mid = "0";
      right = `${signed(hi, 0)} people arrive`;
    } else {
      title = `Model agreement on the direction of change, ${scenLabel()}`;
      left = "50 % (models split)";
      right = "100 % (all agree)";
    }
    const unitNote =
      st.units === "regions"
        ? `<p class="hint">Regions: population-weighted mean of their hexagons (geoBoundaries first-level units).</p>`
        : "";
    $("#legend").innerHTML = `
      <h2 class="label">${escapeHtml(title)}</h2>
      <div class="ramp" style="background:${cssGradient(stops)}"></div>
      <div class="ramp-labels"><span>${left}</span>${mid ? `<span>${mid}</span>` : ""}<span>${right}</span></div>
      ${ramp === "migration" ? `<p class="hint">Colour scale is logarithmic. Values are 20-year averages (Niva et al. 2023).</p>` : ""}
      <p class="hint"><span class="swatch nodata"></span> Grey: no score (uninhabitable mask or missing data).</p>${unitNote}`;
  }

  const scenLabel = (): string => m.scenarios.find((s) => s.id === st.scenario)?.label ?? st.scenario;

  // ---------- controls ----------
  const scenSeg = $("#scenario-seg");
  scenSeg.innerHTML = m.scenarios
    .map((s) => `<button role="radio" data-value="${s.id}">${escapeHtml(s.label)}</button>`)
    .join("");

  const presetsEl = $("#presets");
  presetsEl.innerHTML =
    Object.entries(m.presets)
      .map(
        ([id, p]) =>
          `<button role="radio" data-preset="${id}" title="${escapeHtml(p.description)}"><strong>${escapeHtml(p.label)}</strong><span>${escapeHtml(p.description)}</span></button>`,
      )
      .join("") + `<button role="radio" data-preset="custom" hidden><strong>Custom</strong><span>Your own weights.</span></button>`;

  const sliders = $("#sliders");
  sliders.innerHTML = m.themes
    .map(
      (t) => `<label class="slider"><span class="name">${THEME_LABELS[t] ?? t}</span>
        <input type="range" min="0" max="0.6" step="0.01" data-theme-weight="${t}" />
        <output data-out="${t}"></output></label>`,
    )
    .join("");

  function syncControls(): void {
    document.querySelectorAll<HTMLElement>(".seg[data-key]").forEach((seg) => {
      const key = seg.dataset.key as keyof State;
      seg.querySelectorAll<HTMLButtonElement>("button").forEach((b) => {
        b.setAttribute("aria-checked", String(String(st[key]) === b.dataset.value));
      });
    });
    presetsEl.querySelectorAll<HTMLButtonElement>("button").forEach((b) => {
      b.setAttribute("aria-checked", String(b.dataset.preset === st.preset));
      if (b.dataset.preset === "custom") b.hidden = st.preset !== "custom";
    });
    const total = Object.values(st.weights).reduce((a, b) => a + b, 0) || 1;
    sliders.querySelectorAll<HTMLInputElement>("input").forEach((inp) => {
      const t = inp.dataset.themeWeight as string;
      inp.value = String(st.weights[t] ?? 0);
      const out = sliders.querySelector<HTMLOutputElement>(`output[data-out="${t}"]`);
      if (out) out.textContent = `${Math.round(((st.weights[t] ?? 0) / total) * 100)} %`;
    });
    $("#period-section").classList.toggle("disabled", st.view !== "haven");
    $("#scenario-section").classList.toggle("disabled", st.view === "migration");
    $("#view-hint").textContent = VIEW_HINTS[st.view];
    const sm = m.scenarios.find((s) => s.id === st.scenario);
    $("#scenario-hint").textContent = sm?.description ?? "";
    $("#theme-toggle").textContent = st.theme === "dark" ? "Light mode" : "Dark mode";
    document.documentElement.dataset.theme = st.theme;
  }

  function rescore(): void {
    scores = scorer.score(st.scenario, st.weights, st.adaptive);
    recolor();
    renderRankings();
    if (st.region) renderRegionDetails(st.region);
    else if (st.selected !== null) renderDetails(st.selected);
    writeHash(st, ds);
  }

  document.querySelectorAll<HTMLElement>(".seg[data-key]").forEach((seg) => {
    seg.addEventListener("click", (e) => {
      const b = (e.target as HTMLElement).closest("button");
      if (!b || !b.dataset.value) return;
      const key = seg.dataset.key as "view" | "period" | "scenario" | "rank" | "units";
      if (key === "rank") {
        st.rank = b.dataset.value as RankKind;
        syncControls();
        renderRankings();
        return;
      }
      (st as unknown as Record<string, string>)[key] = b.dataset.value;
      if (key === "period" && st.view !== "haven") st.view = "haven";
      syncControls();
      if (key === "scenario") rescore();
      else {
        recolor();
        writeHash(st, ds);
      }
    });
  });

  presetsEl.addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest("button");
    const id = b?.dataset.preset;
    if (!id || id === "custom") return;
    st.preset = id;
    st.weights = { ...m.presets[id].weights };
    syncControls();
    rescore();
  });

  let pending = 0;
  sliders.addEventListener("input", (e) => {
    const inp = e.target as HTMLInputElement;
    const t = inp.dataset.themeWeight;
    if (!t) return;
    st.weights = { ...st.weights, [t]: Number(inp.value) };
    if (Object.values(st.weights).every((w) => w <= 0)) st.weights[t] = 0.01;
    st.preset = "custom";
    syncControls();
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(rescore);
  });

  const adaptiveInput = $<HTMLInputElement>("#adaptive");
  adaptiveInput.addEventListener("input", () => {
    st.adaptive = Number(adaptiveInput.value);
    $("#adaptive-out").textContent = st.adaptive > 0 ? `${Math.round(st.adaptive * 100)} %` : "off";
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(rescore);
  });

  $("#theme-toggle").addEventListener("click", () => {
    st.theme = st.theme === "dark" ? "light" : "dark";
    localStorage.setItem("haven-theme", st.theme);
    map.setPaintProperty("bg", "background-color", RAMPS[st.theme].background);
    map.setPaintProperty("land", "fill-color", RAMPS[st.theme].land);
    map.setPaintProperty("borders", "line-color", RAMPS[st.theme].border);
    syncControls();
    recolor();
  });

  // Tabs.
  const tabs = document.querySelectorAll<HTMLButtonElement>("[data-tab]");
  function showTab(name: "rankings" | "details"): void {
    tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
    $("#tab-rankings").hidden = name !== "rankings";
    $("#tab-details").hidden = name !== "details";
  }
  tabs.forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab as "rankings" | "details")));

  // ---------- rankings ----------
  let rows: RankRow[] = [];
  function renderRankings(): void {
    rows = rank(ds, scores, st.rank, ds.scen[st.scenario].raw("population_2050") as Float32Array);
    const rc = m.rankings;
    const hints: Record<RankKind, string> = {
      places: `Top ${rc.top_n} cells with at least ${population(rc.min_population)} people, by Combined score (${Math.round(m.blend.haven * 100)} % Haven 2050 + ${Math.round(m.blend.change * 100)} % Change rank).`,
      regions: `Population-weighted mean over each first-level region.`,
      countries: `Population-weighted mean over countries with at least ${population(rc.min_country_population)} people.`,
      declines: `Cells with at least ${population(rc.min_population)} people whose Haven score falls the most.`,
    };
    $("#rank-hint").textContent = hints[st.rank];
    const decl = st.rank === "declines";
    $("#rank-table").innerHTML = `
      <thead><tr><th scope="col">#</th><th scope="col">${st.rank === "countries" ? "Country" : st.rank === "regions" ? "Region" : "Place"}</th>
      <th scope="col" class="num">${decl ? "Change" : "Combined"}</th><th scope="col" class="num">Today</th><th scope="col" class="num">2050</th></tr></thead>
      <tbody>${rows
        .map(
          (r, i) => `<tr data-row="${i}" tabindex="0"><td class="num">${i + 1}</td>
          <td><span class="pl">${escapeHtml(r.label)}</span>${r.sub && r.sub !== r.label ? `<span class="sub">${escapeHtml(r.sub)}</span>` : ""}</td>
          <td class="num">${decl ? signed(r.change * 100, 0) : score100(r.combined)}</td>
          <td class="num">${score100(r.havenToday)}</td><td class="num">${score100(r.haven)}</td></tr>`,
        )
        .join("")}</tbody>`;
  }
  const rankTable = $("#rank-table");
  const activateRow = (e: Event): void => {
    const tr = (e.target as HTMLElement).closest<HTMLElement>("tr[data-row]");
    if (!tr) return;
    const row = rows[Number(tr.dataset.row)];
    if (row.region !== undefined) selectRegion({ level: "adm1", id: row.region }, true);
    else select(row.cell, true);
  };
  rankTable.addEventListener("click", activateRow);
  rankTable.addEventListener("keydown", (e) => {
    if ((e as KeyboardEvent).key === "Enter") activateRow(e);
  });

  // ---------- details ----------
  function select(c: number, fly: boolean): void {
    st.selected = c;
    st.region = null;
    renderDetails(c);
    renderLayers();
    showTab("details");
    writeHash(st, ds);
    if (fly) {
      const [lat, lng] = cellToLatLng(ds.cells[c]);
      map.flyTo({ center: [lng, lat], zoom: Math.max(map.getZoom(), 4), speed: 1.4 });
    }
  }

  function renderDetails(c: number): void {
    const sb = ds.scen[st.scenario];
    const agree = agreement()[c];
    const top10 = sb.unit("model_top10")[c];
    const wtop10 = sb.unit("weight_top10")[c];
    const analog = sb.raw("analog")[c];
    const novel = sb.raw("analog_novel")[c] === 1;
    const [lat, lng] = cellToLatLng(ds.cells[c]);
    let analogHtml: string;
    if (analog >= 0) {
      const [alat, alng] = cellToLatLng(ds.cells[analog]);
      const km = haversine(lat, lng, alat, alng);
      analogHtml = `<p>By ${m.future_period} (${escapeHtml(scenLabel())}) the climate here most resembles today's climate
        <strong>${escapeHtml(cellName(analog).replace(/^Near /, "near "))}</strong>, ${escapeHtml(ds.lookup.countries[ds.country[analog]])}
        (${Math.round(km).toLocaleString("en")} km away, ${Math.abs(alat - lat).toFixed(1)}° ${alat < lat ? "towards the equator" : "towards the pole"}).
        ${novel ? `<br><strong class="flag">Novel climate:</strong> even the best match is far; no close present-day analogue exists.` : ""}</p>
        <button class="btn" id="fly-analog" type="button">Show analogue on map</button>`;
    } else {
      analogHtml = "<p>No analogue available.</p>";
    }
    const indRows = m.indicators
      .map((ind) => {
        const lo0 = ind.range[0];
        const hi0 = ind.range[1];
        const today = ds.base.decode(`${ind.id}.value`, lo0, hi0)[c];
        const fut = sb.decode(`${ind.id}.value`, lo0, hi0)[c];
        const lo = sb.decode(`${ind.id}.lo`, lo0, hi0)[c];
        const hi = sb.decode(`${ind.id}.hi`, lo0, hi0)[c];
        const ag = sb.unit(`${ind.id}.agree`)[c];
        const range =
          ind.range_label === "single projection" ? "" : `<span class="sub">${indicatorValue(ind, lo)} – ${indicatorValue(ind, hi)}</span>`;
        return `<tr><th scope="row" title="${escapeHtml(ind.description)}">${escapeHtml(ind.name)}${ind.in_score ? "" : ' <span class="sub">(context only)</span>'}</th>
          <td class="num">${indicatorValue(ind, today)}</td><td class="num">${indicatorValue(ind, fut)}${range}</td>
          <td class="num">${ind.has_ensemble ? pct(ag) : "–"}</td></tr>`;
      })
      .join("");
    $("#details").innerHTML = `
      <h2 class="place">${escapeHtml(cellName(c))}</h2>
      <p class="sub">${escapeHtml(ds.lookup.regions[ds.region[c]])} · ${lat.toFixed(1)}°, ${lng.toFixed(1)}° · ${population(ds.population[c])} people today, ${population((ds.scen[st.scenario].raw("population_2050") as Float32Array)[c])} in 2050 (${escapeHtml(scenLabel())})</p>
      <div class="tiles">
        <div class="tile"><span class="k">Haven today</span><span class="v">${score100(scores.havenToday[c])}</span></div>
        <div class="tile"><span class="k">Haven 2050</span><span class="v">${score100(scores.haven[c])}</span></div>
        <div class="tile"><span class="k">Change</span><span class="v">${signed(scores.change[c] * 100, 0)}</span></div>
        <div class="tile"><span class="k">Confidence</span><span class="v">${pct(agree)}</span></div>
      </div>
      <p class="hint">Combined score ${score100(scores.combined[c])}. In the global top 10 % under ${Math.round(top10 * m.models.length)} of ${m.models.length} individual models, and in ${pct(wtop10)} of 1,000 random weightings.</p>
      <h3 class="label">Climate analogue</h3>
      ${analogHtml}
      <h3 class="label">Indicators (${escapeHtml(scenLabel())})</h3>
      <div class="table-wrap"><table class="ind">
        <thead><tr><th scope="col">Indicator</th><th scope="col" class="num">${m.baseline_period}</th><th scope="col" class="num">${m.future_period}<span class="sub">median, model range</span></th><th scope="col" class="num">Agree</th></tr></thead>
        <tbody>${indRows}</tbody></table></div>`;
    document.getElementById("fly-analog")?.addEventListener("click", () => {
      const [alat, alng] = cellToLatLng(ds.cells[analog]);
      map.fitBounds(
        [
          [Math.min(lng, alng), Math.min(lat, alat)],
          [Math.max(lng, alng), Math.max(lat, alat)],
        ],
        { padding: 120, maxZoom: 5 },
      );
    });
  }

  function selectRegion(r: RegionSel, fly: boolean): void {
    st.region = r;
    st.selected = null;
    renderRegionDetails(r);
    renderLayers();
    showTab("details");
    writeHash(st, ds);
    if (fly) {
      const cells = unitCells(ds.levels[r.level], r.id);
      if (!cells.length) return;
      let w = 180;
      let e = -180;
      let so = 90;
      let n = -90;
      for (const c of cells) {
        const [lat, lng] = cellToLatLng(ds.cells[c]);
        w = Math.min(w, lng);
        e = Math.max(e, lng);
        so = Math.min(so, lat);
        n = Math.max(n, lat);
      }
      map.fitBounds(
        [
          [w - 0.6, so - 0.6],
          [e + 0.6, n + 0.6],
        ],
        { padding: 80, maxZoom: 6 },
      );
    }
  }

  function renderRegionDetails(r: RegionSel): void {
    const l = ds.levels[r.level];
    const u = r.id;
    const sb = ds.scen[st.scenario];
    const p50 = pop2050();
    const { name, sub } = regionLabel(r);
    const mean = (v: Float32Array, pop: Float32Array): number => unitMean(l, u, v, pop);
    const cells = unitCells(l, u);
    const today = mean(scores.havenToday, ds.population);
    const fut = mean(scores.haven, p50);
    const indRows = m.indicators
      .map((ind) => {
        const [lo0, hi0] = ind.range;
        const t = mean(ds.base.decode(`${ind.id}.value`, lo0, hi0), ds.population);
        const f = mean(sb.decode(`${ind.id}.value`, lo0, hi0), p50);
        return `<tr><th scope="row" title="${escapeHtml(ind.description)}">${escapeHtml(ind.name)}${ind.in_score ? "" : ' <span class="sub">(context only)</span>'}</th>
          <td class="num">${indicatorValue(ind, t)}</td><td class="num">${indicatorValue(ind, f)}</td></tr>`;
      })
      .join("");
    const mig = mean(ds.migration, ds.population);
    const parent = r.level === "adm2" ? ds.adm2Parent[u] : -1;
    $("#details").innerHTML = `
      <h2 class="place">${escapeHtml(name)}</h2>
      <p class="sub">${r.level === "adm1" ? "Region" : "District"} · ${escapeHtml(sub)} · ${population(unitPopulation(l, u, ds.population))} people today, ${population(unitPopulation(l, u, p50))} in 2050 (${escapeHtml(scenLabel())})</p>
      <div class="tiles">
        <div class="tile"><span class="k">Haven today</span><span class="v">${score100(today)}</span></div>
        <div class="tile"><span class="k">Haven 2050</span><span class="v">${score100(fut)}</span></div>
        <div class="tile"><span class="k">Change</span><span class="v">${signed(mean(scores.change, p50) * 100, 0)}</span></div>
        <div class="tile"><span class="k">Confidence</span><span class="v">${pct(mean(agreement(), p50))}</span></div>
      </div>
      <p class="hint">Combined score ${score100(mean(scores.combined, p50))}. Population-weighted mean of the ${cells.length} grid cell${cells.length === 1 ? "" : "s"} it overlaps${st.units === "cells" ? " (outlined on the map)" : ""}; the climate data resolve about 25 km, so neighbouring small districts share values.</p>
      <h3 class="label">Migration 2000–2019</h3>
      <p>Net migration <strong>${migrationText(mig)}</strong> (people moving in minus moving out, per 1,000 residents; Niva et al. 2023).</p>
      ${parent >= 0 ? `<button class="btn" id="to-parent" type="button">Show ${escapeHtml(ds.levels.adm1.names[parent])}</button>` : ""}
      <h3 class="label">Indicators (${escapeHtml(scenLabel())}, population-weighted)</h3>
      <div class="table-wrap"><table class="ind">
        <thead><tr><th scope="col">Indicator</th><th scope="col" class="num">${m.baseline_period}</th><th scope="col" class="num">${m.future_period}<span class="sub">model median</span></th></tr></thead>
        <tbody>${indRows}</tbody></table></div>`;
    document.getElementById("to-parent")?.addEventListener("click", () => selectRegion({ level: "adm1", id: parent }, true));
  }

  // ---------- search ----------
  const index = buildSearchIndex(ds);
  const search = $<HTMLInputElement>("#search");
  const list = $<HTMLUListElement>("#search-results");
  let hits: SearchEntry[] = [];
  let active = -1;
  const KIND_LABEL: Record<SearchEntry["kind"], string> = { place: "Place", adm1: "Region", adm2: "District" };
  function renderHits(): void {
    list.innerHTML = hits
      .map(
        (h, i) => `<li role="option" id="hit-${i}" data-i="${i}" aria-selected="${i === active}">
          <span class="pl">${escapeHtml(h.label)}</span><span class="sub">${KIND_LABEL[h.kind]} · ${escapeHtml(h.sub)}</span></li>`,
      )
      .join("");
    list.hidden = hits.length === 0;
    search.setAttribute("aria-expanded", String(hits.length > 0));
    if (active >= 0) search.setAttribute("aria-activedescendant", `hit-${active}`);
    else search.removeAttribute("aria-activedescendant");
  }
  function choose(h: SearchEntry): void {
    hits = [];
    active = -1;
    renderHits();
    search.value = h.label;
    if (h.kind === "place") select(h.id, true);
    else selectRegion({ level: h.kind, id: h.id }, true);
  }
  search.addEventListener("input", () => {
    hits = searchIndex(index, search.value);
    active = -1;
    renderHits();
  });
  search.addEventListener("keydown", (e) => {
    if (!hits.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
      renderHits();
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(hits[Math.max(active, 0)]);
    } else if (e.key === "Escape") {
      hits = [];
      renderHits();
    }
  });
  list.addEventListener("mousedown", (e) => {
    const li = (e.target as HTMLElement).closest<HTMLElement>("li[data-i]");
    if (li) {
      e.preventDefault();
      choose(hits[Number(li.dataset.i)]);
    }
  });
  search.addEventListener("blur", () => {
    hits = [];
    renderHits();
  });

  // ---------- go ----------
  syncControls();
  map.on("load", () => {
    recolor();
    renderRankings();
    if (st.region) selectRegion(st.region, true);
    else if (st.selected !== null) select(st.selected, true);
    $("#loading").hidden = true;
  });
}

function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = Math.PI / 180;
  const a =
    Math.sin(((lat2 - lat1) * r) / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(((lon2 - lon1) * r) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(a));
}

main().catch((err: unknown) => {
  const el = document.getElementById("loading");
  if (el) el.textContent = `Could not load the data: ${String(err)}`;
  console.error(err);
});
