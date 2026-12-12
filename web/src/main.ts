import "maplibre-gl/dist/maplibre-gl.css";
import "./style.css";

import { H3HexagonLayer } from "@deck.gl/geo-layers";
import { ScatterplotLayer } from "@deck.gl/layers";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { cellToLatLng } from "h3-js";
import maplibregl from "maplibre-gl";

import { type RampName, type Theme, RAMPS, cssGradient, interpolate, rampColors } from "./colors";
import { type Dataset, loadDataset } from "./data";
import { escapeHtml, indicatorValue, pct, population, score100, signed } from "./format";
import { type RankKind, type RankRow, rank } from "./rankings";
import { Scorer, type Scores } from "./score";

type View = "haven" | "change" | "confidence";
type Period = "today" | "2050";

interface State {
  view: View;
  period: Period;
  scenario: string;
  preset: string; // preset id or "custom"
  weights: Record<string, number>;
  adaptive: number;
  rank: RankKind;
  selected: number | null;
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
  if (v === "haven" || v === "change" || v === "confidence") out.view = v;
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
  if (st.selected !== null) p.set("cell", ds.cells[st.selected]);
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
    rank: "places",
    selected: null,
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

  function valueFor(c: number): number {
    if (st.view === "change") return scores.change[c];
    if (st.view === "confidence") return ds.scen[st.scenario].unit("change_agree")[c];
    return st.period === "today" ? scores.havenToday[c] : scores.haven[c];
  }

  let agreeCache: { s: string; v: Float32Array } | null = null;
  function agreement(): Float32Array {
    if (!agreeCache || agreeCache.s !== st.scenario) {
      agreeCache = { s: st.scenario, v: ds.scen[st.scenario].unit("change_agree") };
    }
    return agreeCache.v;
  }

  function recolor(): void {
    let ramp: RampName;
    let values: Float32Array;
    if (st.view === "haven") {
      ramp = "haven";
      values = st.period === "today" ? scores.havenToday : scores.haven;
      // Shared domain for today and 2050 so the toggle shows real change.
      const [lo, hi] = quantile([scores.havenToday, scores.haven], [0.01, 0.99]);
      legendDomain = [lo, hi];
    } else if (st.view === "change") {
      ramp = "diverging";
      values = scores.change;
      const [lo, hi] = quantile([scores.change], [0.02, 0.98]);
      const r = Math.max(Math.abs(lo), Math.abs(hi), 1e-6);
      legendDomain = [-r, r];
    } else {
      ramp = "confidence";
      values = agreement();
      legendDomain = [0.5, 1];
    }
    const stops = rampColors(st.theme, ramp);
    const [lo, hi] = legendDomain;
    for (let c = 0; c < n; c++) {
      const v = values[c];
      const o = c * 4;
      if (!(v === v)) {
        colors[o] = colors[o + 1] = colors[o + 2] = 128;
        colors[o + 3] = 60;
        continue;
      }
      const [r, g, b] = interpolate(stops, (v - lo) / (hi - lo));
      colors[o] = r;
      colors[o + 1] = g;
      colors[o + 2] = b;
      colors[o + 3] = 235;
    }
    colorVersion++;
    renderLegend(ramp);
    renderLayers();
  }

  function renderLayers(): void {
    const sel = st.selected;
    const analog = sel !== null ? ds.scen[st.scenario].raw("analog")[sel] : -1;
    const highlight = [sel, analog].filter((x): x is number => x !== null && x >= 0);
    overlay.setProps({
      layers: [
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
          onHover: ({ index, x, y }) => showTooltip(index >= 0 ? index : undefined, x, y),
          onClick: ({ index }) => {
            if (index >= 0) select(index, false);
          },
        }),
        new H3HexagonLayer<number>({
          id: "highlight",
          data: highlight,
          getHexagon: (i: number) => ds.cells[i],
          filled: false,
          stroked: true,
          extruded: false,
          getLineColor: (i: number) => (i === sel ? (st.theme === "dark" ? [255, 255, 255] : [25, 25, 25]) : [244, 114, 48]),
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
          getLineColor: (i: number) =>
            i === sel ? (st.theme === "dark" ? [255, 255, 255] : [25, 25, 25]) : [244, 114, 48],
          updateTriggers: { getLineColor: [sel, st.theme] },
        }),
      ],
    });
  }

  function cellName(c: number): string {
    const place = ds.lookup.places[ds.place[c]].replace(/, $/, "");
    // Without a named place within 150 km, use the region name ("Region · Country" in the lookup).
    return place.startsWith("—") ? ds.lookup.regions[ds.region[c]].split(" · ")[0] : `Near ${place}`;
  }

  function showTooltip(c: number | undefined, x: number, y: number): void {
    if (c === undefined || c === null) {
      tooltip.hidden = true;
      return;
    }
    const v = valueFor(c);
    const label =
      st.view === "change"
        ? `Change ${signed(v * 100, 0)} points`
        : st.view === "confidence"
          ? `${pct(v)} of models agree`
          : `Haven ${score100(v)} / 100`;
    tooltip.innerHTML = `<strong>${escapeHtml(cellName(c))}</strong><br>${escapeHtml(ds.lookup.countries[ds.country[c]])}<br>${label}`;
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
    } else {
      title = `Model agreement on the direction of change, ${scenLabel()}`;
      left = "50 % (models split)";
      right = "100 % (all agree)";
    }
    $("#legend").innerHTML = `
      <h2 class="label">${escapeHtml(title)}</h2>
      <div class="ramp" style="background:${cssGradient(stops)}"></div>
      <div class="ramp-labels"><span>${left}</span>${mid ? `<span>${mid}</span>` : ""}<span>${right}</span></div>
      <p class="hint"><span class="swatch nodata"></span> Grey: no score (uninhabitable mask or missing data).</p>`;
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
    if (st.selected !== null) renderDetails(st.selected);
    writeHash(st, ds);
  }

  document.querySelectorAll<HTMLElement>(".seg[data-key]").forEach((seg) => {
    seg.addEventListener("click", (e) => {
      const b = (e.target as HTMLElement).closest("button");
      if (!b || !b.dataset.value) return;
      const key = seg.dataset.key as "view" | "period" | "scenario" | "rank";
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
    if (tr) select(rows[Number(tr.dataset.row)].cell, true);
  };
  rankTable.addEventListener("click", activateRow);
  rankTable.addEventListener("keydown", (e) => {
    if ((e as KeyboardEvent).key === "Enter") activateRow(e);
  });

  // ---------- details ----------
  function select(c: number, fly: boolean): void {
    st.selected = c;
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

  // ---------- search ----------
  const byPlace = new Map<string, number>();
  for (let c = 0; c < n; c++) {
    const name = ds.lookup.places[ds.place[c]].replace(/, $/, "");
    if (name.startsWith("—")) continue;
    const prev = byPlace.get(name);
    if (prev === undefined || ds.population[c] > ds.population[prev]) byPlace.set(name, c);
  }
  const placeNames = [...byPlace.keys()].sort((a, b) => ds.population[byPlace.get(b) as number] - ds.population[byPlace.get(a) as number]);
  $("#place-list").innerHTML = placeNames.slice(0, 3000).map((p) => `<option value="${escapeHtml(p)}"></option>`).join("");
  const search = $<HTMLInputElement>("#search");
  search.addEventListener("change", () => {
    const c = byPlace.get(search.value);
    if (c !== undefined) select(c, true);
  });

  // ---------- go ----------
  syncControls();
  map.on("load", () => {
    recolor();
    renderRankings();
    if (st.selected !== null) select(st.selected, true);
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
