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

import { type Outlines, outlines } from "./boundaries";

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
  numbersSection,
  shifts,
  targetValue,
  verdict,
  whySentence,
} from "./answer";
import { MAP, cssGradient, hexToRgb, interpolate } from "./colors";
import { type Dataset, type RegionLevelName, loadDataset } from "./data";
import { escapeHtml, pct, population, score100, signed } from "./format";
import { type RankKind, type RankRow, rank } from "./rankings";
import { type SearchEntry, aggregate, buildSearchIndex, search as searchIndex, unitCells, unitCount } from "./regions";
import { Scorer, type Scores } from "./score";

type View = "haven" | "change";
type Mode = "landing" | "explore" | "answer";

interface State {
  mode: Mode;
  view: View;
  scenario: string;
  preset: string; // preset id or "custom"
  weights: Record<string, number>;
  adaptive: number;
  rank: RankKind;
  target: Target | null;
  showAnalogue: boolean;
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
};

const VIEW_HINTS: Record<View, string> = {
  haven:
    "Haven score around 2050, 0–100: higher means a more liveable climate. Red is below the typical region, blue above.",
  change: "How each region's Haven score moves from 1995–2014 to 2041–2060.",
};

// One line per scenario for the landing card.
const SCEN_BLURB: Record<string, string> = {
  ssp245: "roughly where today's policies lead",
  ssp370: "regional rivalry and slow progress",
  ssp585: "a stress test, not an expected outcome",
};

// Example places on the landing page, hand-picked across continents and climates, west to east
// (searched by name; skipped if absent).
const TICKETS = ["Phoenix", "São Paulo", "Madrid", "Lagos", "Cairo", "Delhi", "Beijing", "Jakarta", "Melbourne"];

const HOME_VIEW = (narrow: boolean): { center: [number, number]; zoom: number } =>
  narrow ? { center: [10, 30], zoom: 0.4 } : { center: [-20, 22], zoom: 1.55 };

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`missing element ${sel}`);
  return el;
};


function readHash(ds: Dataset): Partial<State> {
  const p = new URLSearchParams(location.hash.slice(1));
  const out: Partial<State> = {};
  const v = p.get("view");
  if (v === "haven" || v === "change") out.view = v;
  const s = p.get("s");
  if (s && ds.manifest.scenarios.some((x) => x.id === s)) out.scenario = s;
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

async function main(): Promise<void> {
  // Load the scenario the link asks for first; the others follow in the background.
  const linked = new URLSearchParams(location.hash.slice(1)).get("s") ?? undefined;
  const ds = await loadDataset(`${import.meta.env.BASE_URL}data/`, fetch, linked);
  const scorer = new Scorer(ds);
  const m = ds.manifest;

  const st: State = {
    mode: "landing",
    view: "change",
    scenario: m.scenarios[0].id,
    preset: m.default_preset,
    weights: { ...m.presets[m.default_preset].weights },
    adaptive: 0,
    rank: "regions",
    target: null,
    showAnalogue: false,
    ...readHash(ds),
  };
  if (st.preset !== "custom") st.weights = { ...m.presets[st.preset].weights };

  let scores: Scores = scorer.score(st.scenario, st.weights, st.adaptive);
  const cellUnit = cellUnits(ds);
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
  });

  // ---------- map ----------
  const isNarrow = (): boolean => window.innerWidth < 900;
  const map = new maplibregl.Map({
    container: "map",
    style: {
      version: 8,
      sources: {},
      // Regions and their borders are drawn by deck.gl from one TopoJSON (see boundaries.ts).
      layers: [{ id: "bg", type: "background", paint: { "background-color": MAP.background } }],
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
    const info = overlay.pickObject({ x: e.point.x, y: e.point.y, layerIds: ["adm1", "adm2"] });
    const r = (info?.object as GeoJSON.Feature | undefined)?.properties?.r;
    if (typeof r === "number") openAnswer({ kind: "region", level: info?.layer?.id === "adm2" ? "adm2" : "adm1", id: r });
  });

  const tooltip = $("#tooltip");
  // deck.gl only reports hover while the pointer is on the canvas; leaving onto a panel or the
  // search list must hide the tooltip too.
  map.getCanvasContainer().addEventListener("mouseleave", () => {
    tooltip.hidden = true;
  });
  const adm1 = ds.levels.adm1;
  const nAdm1 = adm1.ptr.length - 1;
  const regionColors = new Uint8Array(nAdm1 * 4);
  let regionValues: Float32Array = new Float32Array(nAdm1);
  const lines1 = outlines(ds.adm1Topo, "adm1", adm1.country);
  // Districts (ADM2) replace the ADM1 fills once zoomed in; their outlines load on first use.
  const adm2 = ds.levels.adm2;
  const ADM2_ZOOM = 4.5;
  const regionColors2 = new Uint8Array(unitCount(adm2) * 4);
  let regionValues2: Float32Array = new Float32Array(unitCount(adm2));
  let lines2: Outlines | null = null;
  let adm2Requested = false;
  function ensureAdm2(): void {
    if (adm2Requested) return;
    adm2Requested = true;
    ds.adm2Topo()
      .then((t) => {
        lines2 = outlines(t, "adm2", adm2.country, ds.adm2Parent);
        recolor();
      })
      .catch((err: unknown) => {
        adm2Requested = false;
        console.error(err);
      });
  }
  const showAdm2 = (): boolean => lines2 !== null && map.getZoom() >= ADM2_ZOOM;
  let shownAdm2 = false;
  map.on("zoom", () => {
    if (map.getZoom() >= ADM2_ZOOM - 1) ensureAdm2();
    if (showAdm2() !== shownAdm2) {
      tooltip.hidden = true;
      renderLayers();
    }
  });
  let colorVersion = 0;
  let legendDomain: [number, number] = [0, 1];

  /** Cell values of the current view and the population that weights them in regions. */
  function viewValues(): { values: Float32Array; pop: Float32Array } {
    if (st.view === "change") return { values: scores.change, pop: pop2050() };
    return { values: scores.haven, pop: pop2050() };
  }


  function paint(values: Float32Array, out: Uint8Array, stops: readonly string[]): void {
    const [lo, hi] = legendDomain;
    const nodata = [52, 64, 56];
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
      const [r, g, b] = interpolate(stops, t);
      out[o] = r;
      out[o + 1] = g;
      out[o + 2] = b;
      out[o + 3] = 245;
    }
  }

  function recolor(): void {
    const { values, pop } = viewValues();
    regionValues = aggregate(adm1, values, pop);
    if (lines2) regionValues2 = aggregate(adm2, values, pop);
    // Both views diverge: Change around zero, Haven around the median region (it has no natural zero).
    const [lo, mid, hi] = quantile([regionValues], [0.03, 0.5, 0.97]);
    const centre = st.view === "haven" ? mid : 0;
    const r = Math.max(Math.abs(lo - centre), Math.abs(hi - centre), 1e-6);
    legendDomain = [centre - r, centre + r];
    paint(regionValues, regionColors, MAP.diverging);
    if (lines2) paint(regionValues2, regionColors2, MAP.diverging);
    colorVersion++;
    renderLegend();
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

  function targetAdm2(t: Target): number {
    if (t.kind === "region") return t.level === "adm2" ? t.id : -1;
    return cellUnit.adm2[t.cell];
  }

  // Layers keep stable ids and data so deck.gl tessellates each level once; switching level or
  // colours only toggles visibility or updates colours (rebuilding 49k districts made zooms lag).
  const lineData = new WeakMap<GeoJSON.MultiLineString, GeoJSON.Feature[]>();
  const asFeatures = (g: GeoJSON.MultiLineString | null): GeoJSON.Feature[] => {
    if (!g) return [];
    let f = lineData.get(g);
    if (!f) lineData.set(g, (f = [{ type: "Feature", geometry: g, properties: {} }]));
    return f;
  };
  let selCache: { key: string; data: GeoJSON.Feature[] } | null = null;

  function renderLayers(): void {
    const ink: [number, number, number] = [241, 244, 236];
    const interactive = st.mode !== "landing";
    const level: RegionLevelName = showAdm2() ? "adm2" : "adm1";
    shownAdm2 = level === "adm2";
    const edge = hexToRgb(MAP.border);
    const layers: unknown[] = [];
    const levels: [RegionLevelName, Outlines | null, Uint8Array][] = [
      ["adm1", lines1, regionColors],
      ["adm2", lines2, regionColors2],
    ];
    for (const [lv, o, colors] of levels) {
      if (!o) continue;
      const visible = lv === level;
      layers.push(
        new GeoJsonLayer({
          id: lv,
          data: o.units,
          visible,
          filled: true,
          stroked: false,
          getFillColor: (f: GeoJSON.Feature) => {
            const r = (f.properties as { r: number }).r;
            return [colors[r * 4], colors[r * 4 + 1], colors[r * 4 + 2], colors[r * 4 + 3]];
          },
          pickable: interactive && visible,
          autoHighlight: interactive,
          highlightColor: [123, 79, 208, 140],
          updateTriggers: { getFillColor: colorVersion },
          onHover: ({ object, x, y }) =>
            showTooltip(lv, object ? ((object as GeoJSON.Feature).properties?.r as number) : undefined, x, y),
        }),
      );
      const lines: [string, GeoJSON.MultiLineString | null, number, number][] = [
        ["inner", o.inner, lv === "adm2" ? 0.4 : 0.6, lv === "adm2" ? 150 : 210],
        ["parents", o.parents, 0.9, 230],
        ["countries", o.countries, 1.4, 255],
      ];
      for (const [name, g, width, alpha] of lines) {
        layers.push(
          new GeoJsonLayer({
            id: `${lv}-${name}`,
            data: asFeatures(g),
            visible,
            stroked: true,
            filled: false,
            getLineColor: [...edge, alpha],
            lineWidthUnits: "pixels",
            getLineWidth: width,
          }),
        );
      }
    }
    const o = level === "adm2" && lines2 ? lines2 : lines1;
    const t = st.mode === "answer" ? st.target : null;
    if (t) {
      // On the district map a first-level region is outlined by dissolving its districts, so the
      // outline follows the fills.
      const whole = level === "adm2" && t.kind === "region" && t.level === "adm1";
      const sel = level === "adm2" && !whole ? targetAdm2(t) : targetAdm1(t);
      const key = `${level}:${whole}:${sel}`;
      if (selCache?.key !== key) {
        selCache = {
          key,
          data: whole
            ? [{ type: "Feature", properties: {}, geometry: o.dissolve((r) => ds.adm2Parent[r] === sel) }]
            : o.units.filter((f) => (f.properties as { r: number }).r === sel),
        };
      }
      const outline = selCache.data;
      layers.push(
        new GeoJsonLayer({
          id: "adm1-selected",
          data: outline,
          filled: false,
          stroked: true,
          getLineColor: ink,
          lineWidthUnits: "pixels",
          getLineWidth: 2.5,
        }),
      );
      // The outline marks the place; markers appear only for the climate twin (here and there).
      const marks: { c: number; there: boolean }[] = [];
      if (st.showAnalogue) {
        const b = analogueBrief({ ds, scenario: st.scenario }, t);
        if (b) marks.push({ c: b.here, there: false }, { c: b.there, there: true });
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
            getFillColor: (d) => (d.there ? [123, 79, 208] : [15, 26, 20]),
            lineWidthUnits: "pixels",
            getLineWidth: 3,
            getLineColor: (d) => (d.there ? [255, 255, 255] : ink),
          }),
        );
      }
    }
    overlay.setProps({ layers: layers as never });
  }

  function valueLabel(v: number): string {
    if (!(v === v)) return "No data";
    if (st.view === "change") return `Change ${signed(v * 100, 0)} points to 2050`;
    return `Haven ${score100(v)} / 100 in 2050`;
  }

  function showTooltip(level: RegionLevelName, r: number | undefined, x: number, y: number): void {
    if (r === undefined) {
      tooltip.hidden = true;
      return;
    }
    const l = ds.levels[level];
    const country = ds.lookup.region_countries[l.country[r]] ?? "";
    const parent = level === "adm2" && ds.adm2Parent[r] >= 0 ? adm1.names[ds.adm2Parent[r]] : "";
    const where = [parent, country].filter((x) => x && x !== l.names[r]).join(", ");
    const v = level === "adm2" ? regionValues2[r] : regionValues[r];
    tooltip.innerHTML = `<strong>${escapeHtml(l.names[r])}</strong><br><span class="v">${escapeHtml(where)}</span><br>${valueLabel(v)}`;
    tooltip.style.left = `${Math.min(x + 14, window.innerWidth - 290)}px`;
    tooltip.style.top = `${y + 14}px`;
    tooltip.hidden = false;
  }

  // ---------- legend ----------
  function renderLegend(): void {
    const stops = MAP.diverging;
    const [lo, hi] = legendDomain;
    let left: string;
    let right: string;
    let mid = "";
    let title: string;
    let note = "";
    if (st.view === "haven") {
      title = `Haven score, ${m.future_period}, ${scenLabel()}`;
      left = `${score100(lo)} less liveable`;
      mid = `${score100((lo + hi) / 2)} typical`;
      right = `${score100(hi)} more`;
    } else {
      title = `Change in Haven score to ${m.future_period}, ${scenLabel()}`;
      left = `${signed(lo * 100, 0)} worse`;
      mid = "0";
      right = `${signed(hi * 100, 0)} better`;
    }
    $("#legend").innerHTML = `
      <p class="t">${escapeHtml(title)}</p>
      <div class="ramp" style="background:${cssGradient(stops)}"></div>
      <div class="ramp-labels"><span>${left}</span>${mid ? `<span>${mid}</span>` : ""}<span>${right}</span></div>
      <p class="hint"><span class="swatch nodata"></span>No data${note ? `. ${escapeHtml(note)}.` : ""}</p>`;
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
      if (out) out.textContent = `${Math.round(((st.weights[t] ?? 0) / total) * 100)}\u00a0%`;
    });
    $("#ex-title").textContent = VIEW_TITLES[st.view];
    $("#view-hint").textContent = VIEW_HINTS[st.view];
    const navKey = st.mode === "explore" ? "change" : "landing";
    document.querySelectorAll<HTMLAnchorElement>(".topbar nav a[data-go]").forEach((a) => {
      const k = a.dataset.view ?? a.dataset.go;
      if (k === navKey) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }

  // Switch scenario once its data is there (usually already, from the background load).
  async function setScenario(id: string): Promise<void> {
    if (id === st.scenario) return;
    if (!(id in ds.scen)) {
      // Still downloading: show which button is waiting.
      const btns = document.querySelectorAll<HTMLElement>(`[data-value="${id}"], [data-scen="${id}"]`);
      btns.forEach((b) => b.setAttribute("aria-busy", "true"));
      await ds.loadScenario(id);
      btns.forEach((b) => b.removeAttribute("aria-busy"));
    }
    st.scenario = id;
    syncControls();
    rescore();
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
    // Always: on first load the mode can arrive from the URL before the map has its final size.
    if (before !== mode || mode === "answer") map.resize();
    // On a phone the explore card is a bottom sheet: centre the map in the part above it.
    const sheet = mode === "explore" && isNarrow() ? $("#explore").offsetHeight : 0;
    if (map.getPadding().bottom !== sheet) map.setPadding({ top: 0, right: 0, left: 0, bottom: sheet });
    renderLayers();
    writeHash(st, ds);
  }

  document.querySelectorAll<HTMLElement>(".seg[data-key]").forEach((seg) => {
    seg.addEventListener("click", (e) => {
      const b = (e.target as HTMLElement).closest("button");
      if (!b || !b.dataset.value) return;
      const key = seg.dataset.key as "view" | "scenario" | "rank";
      if (key === "rank") {
        st.rank = b.dataset.value as RankKind;
        syncControls();
        renderRankings();
        return;
      }
      if (key === "scenario") {
        void setScenario(b.dataset.value);
        return;
      }
      st.view = b.dataset.value as State["view"];
      syncControls();
      recolor();
      writeHash(st, ds);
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
    $("#adaptive-out").textContent = st.adaptive > 0 ? `${Math.round(st.adaptive * 100)}\u00a0%` : "off";
    cancelAnimationFrame(pending);
    pending = requestAnimationFrame(rescore);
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
      places: `Top ${rc.top_n} places with at least ${population(rc.min_population)} people, by Combined score (${Math.round(m.blend.haven * 100)}\u00a0% Haven 2050 + ${Math.round(m.blend.change * 100)}\u00a0% Change rank).`,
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
    $("#answer-body").innerHTML = `
      <header class="verdict ${v.tone}">
        <p class="crumb">${crumb.length ? `${escapeHtml(crumb.join(", "))}<br>` : ""}<span class="pop">${escapeHtml(people)}</span></p>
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
        <nav class="jump" aria-label="On this page"><a href="#a-changes">What changes</a><a href="#a-analogue">Climate twin</a></nav>
      </header>
      ${changesSection(c, t, sh, d.title)}
      ${analogueSection(c, t, d.title)}
      ${numbersSection(c, t)}
      <p class="answer-foot">${t.kind === "region" ? "Regional values are population-weighted means of the ~25 km climate grid. " : ""}Scores use the “${escapeHtml(st.preset === "custom" ? "custom" : m.presets[st.preset].label)}” weighting. <a href="about.html">How it works</a>.</p>`;
  }

  $("#answer-body").addEventListener("click", (e) => {
    const el = e.target as HTMLElement;
    const sb = el.closest<HTMLElement>("[data-scen]");
    if (sb?.dataset.scen) {
      void setScenario(sb.dataset.scen);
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
            <span class="pl">${escapeHtml(h.label)}</span><span class="kind">${KIND_LABEL[h.kind]}</span><span class="sub">${escapeHtml(h.sub)}</span></li>`,
        )
        .join("");
      list.hidden = hits.length === 0;
      if (hits.length) tooltip.hidden = true;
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
    $("#findings").innerHTML = `
      <div><b>${Math.round((100 * worse) / all)}&nbsp;%</b>of people in 2050 live where the climate gets less liveable (${escapeHtml(scenLabel())}). <a href="#m=explore&amp;view=change" data-go2="change">See the map</a></div>
      <div class="scen-card"><h3>Three possible futures</h3><ul>${m.scenarios
        .map((x) => `<li><strong>${escapeHtml(SCEN_WORDS[x.id] ?? x.label)}</strong> ${escapeHtml(x.label)}: ${escapeHtml(SCEN_BLURB[x.id] ?? "")}</li>`)
        .join("")}</ul></div>`;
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
    // While idle: the other scenarios, so switching is instant, and the districts, so the first
    // zoom past ADM2_ZOOM is smooth.
    setTimeout(() => {
      // One at a time, so each finishes as early as possible.
      void m.scenarios.reduce<Promise<unknown>>((p, sc) => p.then(() => ds.loadScenario(sc.id)), Promise.resolve());
    }, 500);
    setTimeout(ensureAdm2, 1500);
  });
}

main().catch((err: unknown) => {
  const el = document.getElementById("loading");
  if (el) el.textContent = `Could not load the data: ${String(err)}`;
  console.error(err);
});
