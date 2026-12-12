import "maplibre-gl/dist/maplibre-gl.css";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource/figtree/400.css";
import "@fontsource/figtree/500.css";
import "@fontsource/figtree/600.css";
import "@fontsource/figtree/700.css";
import "./style.css";

import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { cellToLatLng, latLngToCell } from "h3-js";
import maplibregl from "maplibre-gl";

import {
  type AnswerCtx,
  type Target,
  SCEN_WORDS,
  analogueBrief,
  analogueSection,
  cellPlace,
  cellUnits,
  changesSection,
  countryOf,
  describe,
  distanceText,
  haversine,
  housingSection,
  migrationByCountry,
  migrationSection,
  numbersSection,
  shifts,
  targetCell,
  targetValue,
  verdict,
  whySentence,
} from "./answer";
import { type RampName, type Theme, RAMPS, cssGradient, interpolate, rampColors } from "./colors";
import { type Dataset, loadDataset } from "./data";
import { escapeHtml, migrationText, pct, population, score100, signed } from "./format";
import { type RankKind, type RankRow, rank } from "./rankings";
import { type SearchEntry, aggregate, buildSearchIndex, search as searchIndex, unitCells } from "./regions";
import { Scorer, type Scores } from "./score";

type View = "haven" | "change" | "confidence" | "migration" | "housing";
type Period = "today" | "2050";
type Mode = "landing" | "explore" | "answer";

interface State {
  mode: Mode;
  view: View;
  period: Period;
  scenario: string;
  preset: string; // preset id or "custom"
  weights: Record<string, number>;
  adaptive: number;
  rank: RankKind;
  target: Target | null;
  showAnalogue: boolean;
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

const VIEW_TITLES: Record<View, string> = {
  haven: "How liveable is the climate?",
  change: "Where does it get worse?",
  confidence: "How sure are the models?",
  migration: "Where did people move?",
  housing: "Where did house prices rise?",
};

const VIEW_HINTS: Record<View, string> = {
  haven: "Haven score, 0–100: higher means a more liveable climate, ranked against all inhabited land today and in 2050.",
  change: "How each region's Haven score moves from 1995–2014 to 2041–2060.",
  confidence: "Share of the eight climate models that agree on the direction of the change.",
  migration: "Observed net migration 2000–2019 (Niva et al. 2023). Not a projection.",
  housing: "Nominal house-price growth 2015–2024 against the country's average, where open local data exist.",
};

// Example places on the landing page (searched by name; skipped if absent).
const TICKETS = ["Phoenix", "Lagos", "Delhi", "Madrid", "Munich", "Toronto", "Jakarta", "Melbourne"];

const HOME_VIEW = (narrow: boolean): { center: [number, number]; zoom: number } =>
  narrow ? { center: [10, 30], zoom: 0.4 } : { center: [-20, 22], zoom: 1.55 };

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`missing element ${sel}`);
  return el;
};

function initialTheme(): Theme {
  return localStorage.getItem("haven-map") === "light" ? "light" : "dark";
}

function readHash(ds: Dataset): Partial<State> {
  const p = new URLSearchParams(location.hash.slice(1));
  const out: Partial<State> = {};
  const v = p.get("view");
  if (v === "haven" || v === "change" || v === "confidence" || v === "migration" || v === "housing") out.view = v;
  const t = p.get("t");
  if (t === "today" || t === "2050") out.period = t;
  const s = p.get("s");
  if (s && s in ds.scen) out.scenario = s;
  const pr = p.get("p");
  if (pr && pr in ds.manifest.presets) out.preset = pr;
  const r = p.get("r");
  const c = p.get("cell");
  if (r) {
    const [lv, id] = r.split(":");
    const i = Number(id);
    if ((lv === "adm1" || lv === "adm2") && Number.isInteger(i) && i >= 0 && i < ds.levels[lv].ptr.length - 1) {
      out.target = { kind: "region", level: lv, id: i };
    }
  } else if (c) {
    const i = ds.cells.indexOf(c);
    if (i >= 0) out.target = { kind: "place", cell: i };
  }
  if (out.target) out.mode = "answer";
  else if (p.get("m") === "explore" || v) out.mode = "explore";
  return out;
}

function writeHash(st: State, ds: Dataset): void {
  if (st.mode === "landing") {
    history.replaceState(null, "", location.pathname + location.search);
    return;
  }
  const p = new URLSearchParams();
  if (st.mode === "explore") p.set("m", "explore");
  p.set("view", st.view);
  p.set("t", st.period);
  p.set("s", st.scenario);
  if (st.preset !== "custom") p.set("p", st.preset);
  const t = st.target;
  if (st.mode === "answer" && t) {
    if (t.kind === "region") p.set("r", `${t.level}:${t.id}`);
    else p.set("cell", ds.cells[t.cell]);
  }
  history.replaceState(null, "", `#${p.toString()}`);
}

function quantile(values: Float32Array[], q: number[]): number[] {
  const all: number[] = [];
  for (const arr of values) for (const v of arr) if (v === v) all.push(v);
  all.sort((a, b) => a - b);
  return q.map((x) => all[Math.min(all.length - 1, Math.floor(x * all.length))] ?? 0);
}

const rho = (r: number | undefined): string =>
  r === undefined || !(r === r) ? "–" : `${r >= 0 ? "+" : "−"}${Math.abs(r).toFixed(2)}`;

async function main(): Promise<void> {
  const ds = await loadDataset(`${import.meta.env.BASE_URL}data/`);
  const scorer = new Scorer(ds);
  const m = ds.manifest;

  const st: State = {
    mode: "landing",
    view: "change",
    period: "2050",
    scenario: m.scenarios[0].id,
    preset: m.default_preset,
    weights: { ...m.presets[m.default_preset].weights },
    adaptive: 0,
    rank: "regions",
    target: null,
    showAnalogue: false,
    theme: initialTheme(),
    ...readHash(ds),
  };
  if (st.preset !== "custom") st.weights = { ...m.presets[st.preset].weights };

  let scores: Scores = scorer.score(st.scenario, st.weights, st.adaptive);
  const cellUnit = cellUnits(ds);
  const mig = migrationByCountry(ds);
  const cellIndex = new Map<string, number>();
  ds.cells.forEach((h, i) => cellIndex.set(h, i));

  const pop2050 = (): Float32Array => ds.scen[st.scenario].raw("population_2050") as Float32Array;
  let agreeCache: { s: string; v: Float32Array } | null = null;
  function agreement(): Float32Array {
    if (!agreeCache || agreeCache.s !== st.scenario) {
      agreeCache = { s: st.scenario, v: ds.scen[st.scenario].unit("change_agree") };
    }
    return agreeCache.v;
  }
  const scenLabel = (): string => m.scenarios.find((x) => x.id === st.scenario)?.label ?? st.scenario;
  const ctx = (): AnswerCtx => ({
    ds,
    scores,
    scenario: st.scenario,
    scenLabel: `${SCEN_WORDS[st.scenario] ?? ""} (${scenLabel()})`.trim(),
    agreement: agreement(),
    pop2050: pop2050(),
    cellUnit,
    countryMigration: mig.country,
    worldMigration: m.findings?.migration?.world_rate ?? mig.world,
  });

  // ---------- map ----------
  const isNarrow = (): boolean => window.innerWidth < 900;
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
          paint: { "line-color": RAMPS[st.theme].border, "line-width": 0.8, "line-opacity": 0.9 },
        },
      ],
    },
    ...HOME_VIEW(isNarrow()),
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

  // Clicks are picked here: the interleaved overlay does not forward map clicks to layer
  // onClick handlers reliably (hover works, click did not).
  map.on("click", (e) => {
    if (st.mode === "landing") return;
    const info = overlay.pickObject({ x: e.point.x, y: e.point.y, layerIds: ["adm1"] });
    const r = (info?.object as GeoJSON.Feature | undefined)?.properties?.r;
    if (typeof r === "number") openAnswer({ kind: "region", level: "adm1", id: r });
  });

  const tooltip = $("#tooltip");
  const adm1 = ds.levels.adm1;
  const nAdm1 = adm1.ptr.length - 1;
  const regionColors = new Uint8Array(nAdm1 * 4);
  let regionValues: Float32Array = new Float32Array(nAdm1);
  let colorVersion = 0;
  let legendDomain: [number, number] = [0, 1];

  /** Cell values of the current view and the population that weights them in regions. */
  function viewValues(): { values: Float32Array; pop: Float32Array } {
    if (st.view === "migration") return { values: ds.migration, pop: ds.population };
    if (st.view === "housing") return { values: ds.housing.relGrowth, pop: ds.population };
    if (st.view === "change") return { values: scores.change, pop: pop2050() };
    if (st.view === "confidence") return { values: agreement(), pop: pop2050() };
    return st.period === "today"
      ? { values: scores.havenToday, pop: ds.population }
      : { values: scores.haven, pop: pop2050() };
  }

  const rampFor = (view: View): RampName =>
    view === "haven" ? "haven" : view === "change" ? "diverging" : view === "confidence" ? "confidence" : view;

  function paint(values: Float32Array, out: Uint8Array, stops: readonly string[], ramp: RampName): void {
    const [lo, hi] = legendDomain;
    const nodata = st.theme === "dark" ? [52, 64, 56] : [196, 203, 190];
    for (let i = 0; i < values.length; i++) {
      const v = values[i];
      const o = i * 4;
      if (!(v === v)) {
        out[o] = nodata[0];
        out[o + 1] = nodata[1];
        out[o + 2] = nodata[2];
        out[o + 3] = 220;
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
      out[o + 3] = 245;
    }
  }

  function recolor(): void {
    const ramp = rampFor(st.view);
    const { values, pop } = viewValues();
    regionValues = aggregate(adm1, values, pop);
    if (st.view === "haven") {
      // Shared domain for today and 2050 so the toggle shows real change.
      const [lo, hi] = quantile([scores.havenToday, scores.haven], [0.01, 0.99]);
      legendDomain = [lo, hi];
    } else if (st.view === "confidence") {
      legendDomain = [0.5, 1];
    } else {
      const [lo, hi] = quantile([regionValues], [0.03, 0.97]);
      const r = Math.max(Math.abs(lo), Math.abs(hi), 1e-6);
      legendDomain = [-r, r];
    }
    paint(regionValues, regionColors, rampColors(st.theme, ramp), ramp);
    colorVersion++;
    renderLegend(ramp);
    renderLayers();
  }

  function cellPos(c: number): [number, number] {
    const [lat, lng] = cellToLatLng(ds.cells[c]);
    return [lng, lat];
  }

  function targetAdm1(t: Target): number {
    if (t.kind === "region") return t.level === "adm1" ? t.id : ds.adm2Parent[t.id];
    return cellUnit.adm1[t.cell];
  }

  function renderLayers(): void {
    const ink: [number, number, number] = st.theme === "dark" ? [241, 244, 236] : [31, 42, 28];
    const interactive = st.mode !== "landing";
    const layers: unknown[] = [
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
        getLineColor: st.theme === "dark" ? [15, 26, 20, 200] : [248, 250, 245, 200],
        lineWidthUnits: "pixels",
        getLineWidth: 0.5,
        pickable: interactive,
        autoHighlight: interactive,
        highlightColor: [123, 79, 208, 140],
        updateTriggers: { getFillColor: colorVersion, getLineColor: st.theme },
        onHover: ({ object, x, y }) =>
          showTooltip(object ? ((object as GeoJSON.Feature).properties?.r as number) : undefined, x, y),
      }),
    ];
    const t = st.mode === "answer" ? st.target : null;
    if (t) {
      const a1 = targetAdm1(t);
      const outline = (ds.adm1Geo.features as GeoJSON.Feature[]).filter((f) => (f.properties as { r: number }).r === a1);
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
      // Markers: the place itself (a district's most populous spot) and, on request, its analogue.
      const marks: { c: number; there: boolean }[] = [];
      if (t.kind === "place" || t.level === "adm2") {
        const c = targetCell(ctx(), t);
        if (c >= 0) marks.push({ c, there: false });
      }
      if (st.showAnalogue) {
        const b = analogueBrief({ ds, scenario: st.scenario }, t);
        if (b) {
          if (!marks.length) marks.push({ c: b.here, there: false });
          marks.push({ c: b.there, there: true });
        }
      }
      if (marks.length) {
        layers.push(
          new ScatterplotLayer<{ c: number; there: boolean }>({
            id: "marks",
            data: marks,
            getPosition: (d) => cellPos(d.c),
            filled: true,
            stroked: true,
            radiusUnits: "pixels",
            getRadius: 8,
            getFillColor: (d) => (d.there ? [123, 79, 208] : st.theme === "dark" ? [15, 26, 20] : [248, 250, 245]),
            lineWidthUnits: "pixels",
            getLineWidth: 3,
            getLineColor: (d) => (d.there ? [255, 255, 255] : ink),
            updateTriggers: { getFillColor: st.theme, getLineColor: st.theme },
          }),
        );
      }
    }
    overlay.setProps({ layers: layers as never });
  }

  function valueLabel(v: number): string {
    if (!(v === v)) return st.view === "housing" ? "No open local price data" : "No data";
    if (st.view === "change") return `Change ${signed(v * 100, 0)} points to 2050`;
    if (st.view === "confidence") return `${pct(v)} of models agree`;
    if (st.view === "migration") return `Net migration ${migrationText(v)}`;
    if (st.view === "housing") return `${signed(v, 1)} pp a year vs the country`;
    return `Haven ${score100(v)} / 100 (${st.period === "today" ? "today" : "2050"})`;
  }

  function showTooltip(r: number | undefined, x: number, y: number): void {
    if (r === undefined) {
      tooltip.hidden = true;
      return;
    }
    const country = ds.lookup.region_countries[adm1.country[r]] ?? "";
    tooltip.innerHTML = `<strong>${escapeHtml(adm1.names[r])}</strong><br><span class="v">${escapeHtml(country)}</span><br>${valueLabel(regionValues[r])}`;
    tooltip.style.left = `${Math.min(x + 14, window.innerWidth - 290)}px`;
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
    let note = "";
    if (ramp === "haven") {
      title = `Haven score, ${st.period === "today" ? m.baseline_period : `${m.future_period}, ${scenLabel()}`}`;
      left = `${score100(lo)} less liveable`;
      right = `${score100(hi)} more`;
    } else if (ramp === "diverging") {
      title = `Change in Haven score to ${m.future_period}, ${scenLabel()}`;
      left = `${signed(lo * 100, 0)} worse`;
      mid = "0";
      right = `${signed(hi * 100, 0)} better`;
    } else if (ramp === "migration") {
      title = "Net migration 2000–2019, per 1,000 residents a year";
      left = `${signed(lo, 0)} people left`;
      mid = "0";
      right = `${signed(hi, 0)} arrived`;
      note = "Logarithmic colour scale";
    } else if (ramp === "housing") {
      const f = m.findings?.housing;
      title = "House prices 2015–2024 vs the country average, pp a year";
      left = `${signed(lo, 1)} slower`;
      mid = "average";
      right = `${signed(hi, 1)} faster`;
      note = `Open local data for ${f?.countries ?? "some"} countries (${(f?.population_bn ?? 0).toFixed(1)} bn people). Within a country, growth tracked where people moved (ρ = ${rho(f?.migration_rho)}), not how the climate will change (ρ = ${rho(f?.change_rho[st.scenario])})`;
    } else {
      title = `Model agreement on the direction of change, ${scenLabel()}`;
      left = "50 % split";
      right = "100 % all agree";
    }
    $("#legend").innerHTML = `
      <p class="t">${escapeHtml(title)}</p>
      <div class="ramp" style="background:${cssGradient(stops)}"></div>
      <div class="ramp-labels"><span>${left}</span>${mid ? `<span>${mid}</span>` : ""}<span>${right}</span></div>
      <p class="hint"><span class="swatch nodata"></span>${st.view === "housing" ? "No open local price data" : "No data"}${note ? `. ${escapeHtml(note)}.` : ""}</p>`;
  }

  // ---------- controls ----------
  $("#scenario-seg").innerHTML = m.scenarios
    .map((s) => `<button role="radio" data-value="${s.id}" title="${escapeHtml(s.description ?? "")}">${escapeHtml(s.label)}</button>`)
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
    document.body.dataset.mode = st.mode;
    $("#landing").hidden = st.mode !== "landing";
    $("#explore").hidden = st.mode !== "explore";
    $("#answer").hidden = st.mode !== "answer";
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
    const scored = st.view === "haven" || st.view === "change" || st.view === "confidence";
    $("[data-key=period]").classList.toggle("disabled", st.view !== "haven");
    $("#scenario-seg").classList.toggle("disabled", !scored);
    $("#weights").hidden = !scored;
    $("#ranks").hidden = !scored;
    $("#ex-title").textContent = VIEW_TITLES[st.view];
    $("#view-hint").textContent = VIEW_HINTS[st.view];
    $("#theme-toggle").textContent = st.theme === "dark" ? "Light map" : "Dark map";
    const navKey = st.mode === "explore" ? (st.view === "migration" || st.view === "housing" ? st.view : "change") : "landing";
    document.querySelectorAll<HTMLAnchorElement>(".topbar nav a[data-go]").forEach((a) => {
      const k = a.dataset.view ?? a.dataset.go;
      if (k === navKey) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }

  function rescore(): void {
    scores = scorer.score(st.scenario, st.weights, st.adaptive);
    recolor();
    renderRankings();
    renderLanding();
    if (st.mode === "answer" && st.target) renderAnswer(st.target);
    writeHash(st, ds);
  }

  function setMode(mode: Mode): void {
    const before = st.mode;
    st.mode = mode;
    if (mode !== "answer") st.showAnalogue = false;
    syncControls();
    tooltip.hidden = true;
    if (before !== mode) map.resize();
    renderLayers();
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
    localStorage.setItem("haven-map", st.theme);
    map.setPaintProperty("bg", "background-color", RAMPS[st.theme].background);
    map.setPaintProperty("land", "fill-color", RAMPS[st.theme].land);
    map.setPaintProperty("borders", "line-color", RAMPS[st.theme].border);
    syncControls();
    recolor();
  });

  function goExplore(view?: View): void {
    if (view) st.view = view;
    setMode("explore");
    recolor();
  }

  document.querySelectorAll<HTMLAnchorElement>("[data-go]").forEach((a) =>
    a.addEventListener("click", (e) => {
      e.preventDefault();
      if (a.dataset.go === "landing") {
        setMode("landing");
        map.flyTo({ ...HOME_VIEW(isNarrow()), speed: 1.6 });
        if (st.view !== "change") {
          st.view = "change";
          syncControls();
          recolor();
        }
        return;
      }
      goExplore(a.dataset.view as View | undefined);
    }),
  );

  $("#answer-close").addEventListener("click", () => setMode("explore"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && st.mode === "answer") setMode("explore");
  });

  // ---------- rankings ----------
  let rows: RankRow[] = [];
  function renderRankings(): void {
    rows = rank(ds, scores, st.rank, pop2050());
    const rc = m.rankings;
    const hints: Record<RankKind, string> = {
      places: `Top ${rc.top_n} places with at least ${population(rc.min_population)} people, by Combined score (${Math.round(m.blend.haven * 100)} % Haven 2050 + ${Math.round(m.blend.change * 100)} % Change rank).`,
      regions: "First-level regions, population-weighted.",
      countries: `Countries with at least ${population(rc.min_country_population)} people, population-weighted.`,
      declines: `Places with at least ${population(rc.min_population)} people whose Haven score falls the most.`,
    };
    $("#rank-hint").textContent = hints[st.rank];
    const decl = st.rank === "declines";
    $("#rank-table").innerHTML = `
      <thead><tr><th scope="col">#</th><th scope="col">${st.rank === "countries" ? "Country" : st.rank === "regions" ? "Region" : "Place"}</th>
      <th scope="col" class="num">${decl ? "Change" : "Score"}</th><th scope="col" class="num">Today</th><th scope="col" class="num">2050</th></tr></thead>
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
    if (row.region !== undefined) openAnswer({ kind: "region", level: "adm1", id: row.region });
    else openAnswer({ kind: "place", cell: row.cell, label: row.label.split(",")[0] });
  };
  rankTable.addEventListener("click", activateRow);
  rankTable.addEventListener("keydown", (e) => {
    if ((e as KeyboardEvent).key === "Enter") activateRow(e);
  });

  // ---------- answer ----------
  function fitTarget(t: Target): void {
    const cells = t.kind === "region" ? unitCells(ds.levels[t.level], t.id) : [t.cell];
    if (st.showAnalogue) {
      const b = analogueBrief({ ds, scenario: st.scenario }, t);
      if (b) cells.push(b.here, b.there);
    }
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
    const pad = t.kind === "place" && !st.showAnalogue ? 6 : 1;
    map.fitBounds(
      [
        [w - pad, so - pad],
        [e + pad, n + pad],
      ],
      { padding: isNarrow() ? 30 : 70, maxZoom: 5.5, duration: 1200 },
    );
  }

  function openAnswer(t: Target): void {
    st.target = t;
    st.showAnalogue = false;
    renderAnswer(t);
    setMode("answer");
    $("#answer").scrollTop = 0;
    fitTarget(t);
  }

  function targetName(t: Target): string {
    if (t.kind === "place") return t.label ?? cellPlace(ds, t.cell);
    return ds.levels[t.level].names[t.id];
  }

  function renderAnswer(t: Target): void {
    const c = ctx();
    const d = describe(c, t);
    const today = targetValue(c, t, scores.havenToday, ds.population);
    const future = targetValue(c, t, scores.haven, c.pop2050);
    const delta = Math.round(future * 100) - Math.round(today * 100);
    const conf = targetValue(c, t, c.agreement, c.pop2050);
    const v = verdict((future - today) * 100);
    const sh = shifts(c, t);
    const b = analogueBrief(c, t);
    const anchor = targetName(t);
    const analogueLine = b
      ? b.novel
        ? ` No place today has quite the climate ${escapeHtml(anchor)} will have.`
        : ` The climate ${escapeHtml(anchor)} will have already exists today, ${distanceText(b.km)} to the ${b.dir}, around ${escapeHtml(cellPlace(ds, b.there))}${countryOf(ds, b.there) !== countryOf(ds, b.here) ? ` (${escapeHtml(countryOf(ds, b.there))})` : ""}.`
      : "";
    const confWord = conf >= 0.9 ? "Models agree" : conf >= 0.7 ? "Most models agree" : "Models disagree";
    const crumb = d.crumb.filter((x) => x !== d.title);
    const people = `${population(d.people)} people, ${population(d.people2050)} in 2050`;
    const f = m.findings;
    $("#answer-body").innerHTML = `
      <header class="verdict ${v.tone}">
        <p class="crumb">${escapeHtml([...crumb, people].join(" · "))}</p>
        <h1>${escapeHtml(d.title)} ${v.words}.</h1>
        <div class="bignum" role="img" aria-label="Haven score ${score100(today)} today, ${score100(future)} around 2050">
          <div class="n then">${score100(today)}<span class="lbl">today, ${m.baseline_period}</span></div>
          <div class="arrow" aria-hidden="true">→</div>
          <div class="n">${score100(future)}<span class="lbl">2050, ${m.future_period}</span></div>
          <div class="of">Haven score out of 100 (${delta > 0 ? "+" : delta < 0 ? "−" : "±"}${Math.abs(delta)})</div>
        </div>
        <p class="why">${escapeHtml(whySentence(sh))} <b>${confWord} (${pct(conf)}).</b>${analogueLine}</p>
        <div class="scen" role="radiogroup" aria-label="Emissions scenario">
          ${m.scenarios.map((s) => `<button role="radio" data-scen="${s.id}" aria-checked="${s.id === st.scenario}" title="${escapeHtml(s.description ?? "")}">${escapeHtml(SCEN_WORDS[s.id] ?? s.label)}</button>`).join("")}
        </div>
        <p class="scen-note">${escapeHtml(scenLabel())}: ${escapeHtml(m.scenarios.find((s) => s.id === st.scenario)?.description ?? "")}.</p>
        <nav class="jump" aria-label="On this page"><a href="#a-changes">What changes</a><a href="#a-analogue">Climate twin</a><a href="#a-migration">Migration</a><a href="#a-housing">House prices</a></nav>
      </header>
      ${changesSection(c, t, sh, d.title)}
      ${analogueSection(c, t, d.title)}
      ${migrationSection(c, t, d.title, f?.migration ? { change: f.migration.change_rho[st.scenario], density: f.migration.density_rho } : null)}
      ${housingSection(c, t, d.title, f?.housing ? { change: f.housing.change_rho[st.scenario], migration: f.housing.migration_rho, countries: f.housing.countries } : null)}
      ${numbersSection(c, t)}
      <p class="answer-foot">${t.kind === "region" ? "Regional values are population-weighted means of the ~25 km climate grid. " : ""}Scores use the “${escapeHtml(st.preset === "custom" ? "custom" : m.presets[st.preset].label)}” weighting. <a href="about.html">How it works</a>.</p>`;
  }

  $("#answer-body").addEventListener("click", (e) => {
    const el = e.target as HTMLElement;
    const sb = el.closest<HTMLElement>("[data-scen]");
    if (sb?.dataset.scen) {
      if (sb.dataset.scen !== st.scenario) {
        st.scenario = sb.dataset.scen;
        syncControls();
        rescore();
      }
      return;
    }
    const jump = el.closest<HTMLAnchorElement>(".jump a");
    if (jump) {
      e.preventDefault();
      document.querySelector(jump.getAttribute("href") ?? "")?.scrollIntoView({ behavior: "smooth" });
      return;
    }
    if (el.closest("[data-act=show-analogue]") && st.target) {
      st.showAnalogue = true;
      renderLayers();
      fitTarget(st.target);
    }
  });

  // ---------- search ----------
  const index = buildSearchIndex(ds);
  const KIND_LABEL: Record<SearchEntry["kind"], string> = { place: "Place", adm1: "Region", adm2: "District" };
  const choose = (h: SearchEntry): void => {
    if (h.kind === "place") openAnswer({ kind: "place", cell: h.id, label: h.label });
    else openAnswer({ kind: "region", level: h.kind, id: h.id });
  };
  function attachSearch(root: HTMLElement): void {
    const input = root.querySelector("input") as HTMLInputElement;
    const list = root.querySelector("ul") as HTMLUListElement;
    const listId = `${root.id}-list`;
    list.id = listId;
    input.setAttribute("aria-controls", listId);
    let hits: SearchEntry[] = [];
    let active = -1;
    const render = (): void => {
      list.innerHTML = hits
        .map(
          (h, i) => `<li role="option" id="${listId}-${i}" data-i="${i}" aria-selected="${i === active}">
            <span class="pl">${escapeHtml(h.label)}</span><span class="sub">${KIND_LABEL[h.kind]} · ${escapeHtml(h.sub)}</span></li>`,
        )
        .join("");
      list.hidden = hits.length === 0;
      input.setAttribute("aria-expanded", String(hits.length > 0));
      if (active >= 0) input.setAttribute("aria-activedescendant", `${listId}-${active}`);
      else input.removeAttribute("aria-activedescendant");
    };
    const pick = (h: SearchEntry): void => {
      hits = [];
      active = -1;
      render();
      input.value = "";
      input.blur();
      choose(h);
    };
    input.addEventListener("input", () => {
      hits = searchIndex(index, input.value);
      active = -1;
      render();
    });
    input.addEventListener("keydown", (e) => {
      if (!hits.length) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
        render();
      } else if (e.key === "Enter") {
        e.preventDefault();
        pick(hits[Math.max(active, 0)]);
      } else if (e.key === "Escape") {
        hits = [];
        render();
      }
    });
    list.addEventListener("mousedown", (e) => {
      const li = (e.target as HTMLElement).closest<HTMLElement>("li[data-i]");
      if (li) {
        e.preventDefault();
        pick(hits[Number(li.dataset.i)]);
      }
    });
    input.addEventListener("blur", () => {
      hits = [];
      render();
    });
  }
  attachSearch($("#search-hero"));
  attachSearch($("#search-top"));

  // ---------- show my place ----------
  function nearestCell(lat: number, lng: number): number {
    const exact = cellIndex.get(latLngToCell(lat, lng, m.h3_resolution));
    if (exact !== undefined) return exact;
    let best = -1;
    let bd = Infinity;
    for (let c = 0; c < ds.cells.length; c++) {
      if (!(ds.population[c] > 0)) continue;
      const [a, b] = cellToLatLng(ds.cells[c]);
      const d = haversine(lat, lng, a, b);
      if (d < bd) {
        bd = d;
        best = c;
      }
    }
    return bd < 300 ? best : -1;
  }
  $("#locate").addEventListener("click", () => {
    const msg = $("#locate-msg");
    if (!("geolocation" in navigator)) {
      msg.textContent = "Your browser cannot share its location. Type a town above instead.";
      return;
    }
    msg.textContent = "Finding you… (your location stays in your browser)";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const c = nearestCell(pos.coords.latitude, pos.coords.longitude);
        if (c < 0) {
          msg.textContent = "No inhabited land with data near you. Type a town above instead.";
          return;
        }
        msg.textContent = "";
        const a2 = cellUnit.adm2[c];
        openAnswer(a2 >= 0 ? { kind: "region", level: "adm2", id: a2 } : { kind: "place", cell: c });
      },
      () => {
        msg.textContent = "Location not shared. Type your town, region or district above instead.";
        $<HTMLInputElement>("#search-hero input").focus();
      },
      { timeout: 10000, maximumAge: 600000 },
    );
  });

  // ---------- landing: live findings and example tickets ----------
  function renderLanding(): void {
    const p50 = pop2050();
    let worse = 0;
    let all = 0;
    for (let c = 0; c < p50.length; c++) {
      const d = scores.change[c];
      const p = p50[c];
      if (!(d === d) || !(p > 0)) continue;
      all += p;
      if (d * 100 <= -1) worse += p;
    }
    const f = m.findings;
    $("#findings").innerHTML = `
      <div><b>${Math.round((100 * worse) / all)} %</b>of people in 2050 live where the climate gets less liveable (${escapeHtml(scenLabel())})</div>
      ${f?.migration ? `<div><b>ρ ≈ ${rho(f.migration.change_rho[st.scenario])}</b>between where people moved 2000–2019 and how their climate will change. <a href="#m=explore&amp;view=migration" data-go2="migration">See the map</a></div>` : ""}
      ${f?.housing ? `<div><b>ρ ≈ ${rho(f.housing.change_rho[st.scenario])}</b>between local house-price growth 2015–2024 and climate change, in ${f.housing.countries} countries. Prices followed people (ρ = ${rho(f.housing.migration_rho)}). <a href="#m=explore&amp;view=housing" data-go2="housing">See the map</a></div>` : ""}`;
    const seen = new Set<string>();
    const tickets: string[] = [];
    for (const name of TICKETS) {
      const h = searchIndex(index, name, 5).find((x) => x.kind === "place" && x.label.toLowerCase().startsWith(name.toLowerCase()));
      if (!h || seen.has(h.label)) continue;
      seen.add(h.label);
      const a = scores.havenToday[h.id];
      const b = scores.haven[h.id];
      const v = verdict((b - a) * 100);
      const short = v.words.replace(/^(gets|stays) /, "").replace(" liveable", "");
      tickets.push(`<button class="ticket" type="button" data-cell="${h.id}" data-label="${escapeHtml(h.label)}">
        <div class="pl">${escapeHtml(h.label)}</div><div class="sc">${score100(a)}<i>→</i>${score100(b)}</div><div class="d ${v.tone}">${escapeHtml(short)}</div></button>`);
    }
    $("#tickets").innerHTML = tickets.join("");
  }
  $("#tickets").addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest<HTMLElement>("[data-cell]");
    if (b) openAnswer({ kind: "place", cell: Number(b.dataset.cell), label: b.dataset.label });
  });
  $("#findings").addEventListener("click", (e) => {
    const a = (e.target as HTMLElement).closest<HTMLAnchorElement>("[data-go2]");
    if (!a) return;
    e.preventDefault();
    goExplore(a.dataset.go2 as View);
  });

  // ---------- go ----------
  syncControls();
  map.on("load", () => {
    recolor();
    renderRankings();
    renderLanding();
    if (st.mode === "answer" && st.target) openAnswer(st.target);
    $("#loading").hidden = true;
  });
}

main().catch((err: unknown) => {
  const el = document.getElementById("loading");
  if (el) el.textContent = `Could not load the data: ${String(err)}`;
  console.error(err);
});
