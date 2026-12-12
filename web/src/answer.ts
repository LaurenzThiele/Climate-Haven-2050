/**
 * The answer page for one place or region: a verdict, what changes, its climate analogue,
 * observed migration and local house prices. Pure HTML builders over the dataset; main.ts owns
 * state and events.
 */
import { cellToLatLng } from "h3-js";

import type { Bin, Dataset, IndicatorMeta, RegionLevelName } from "./data";
import { escapeHtml, indicatorValue, population } from "./format";
import { unitCount, unitMean, unitPopulation } from "./regions";
import type { Scores } from "./score";

export type Target =
  | { kind: "place"; cell: number; label?: string }
  | { kind: "region"; level: RegionLevelName; id: number };

export interface AnswerCtx {
  ds: Dataset;
  scores: Scores;
  scenario: string;
  scenLabel: string;
  agreement: Float32Array;
  pop2050: Float32Array;
  /** Unit holding most of each cell's people, per level (-1 none). */
  cellUnit: Record<RegionLevelName, Int32Array>;
  /** Population-weighted net migration per country index (ds.country), and the world. */
  countryMigration: Float32Array;
  worldMigration: number;
}

// ---------------------------------------------------------------------------------------------
// Small helpers

const decoded = new WeakMap<Bin, Map<string, Float32Array>>();
/** Decoded field, cached per bin. */
export function field(bin: Bin, name: string, lo: number, hi: number): Float32Array {
  let m = decoded.get(bin);
  if (!m) {
    m = new Map();
    decoded.set(bin, m);
  }
  let v = m.get(name);
  if (!v) {
    v = bin.decode(name, lo, hi);
    m.set(name, v);
  }
  return v;
}

const fin = (v: number): boolean => v === v;

export function haversine(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = Math.PI / 180;
  const a =
    Math.sin(((lat2 - lat1) * r) / 2) ** 2 +
    Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(((lon2 - lon1) * r) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(a));
}

function compass(lat1: number, lon1: number, lat2: number, lon2: number): string {
  const r = Math.PI / 180;
  const y = Math.sin((lon2 - lon1) * r) * Math.cos(lat2 * r);
  const x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos((lon2 - lon1) * r);
  const deg = (Math.atan2(y, x) / r + 360) % 360;
  return ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"][Math.round(deg / 45) % 8];
}

/** Value of a per-cell array for the target (cell value, or the unit's population-weighted mean). */
export function targetValue(ctx: AnswerCtx, t: Target, v: Float32Array, pop: Float32Array): number {
  if (t.kind === "place") return v[t.cell];
  return unitMean(ctx.ds.levels[t.level], t.id, v, pop);
}

/** The cell that represents the target (its most populous cell for a region). */
export function targetCell(ctx: { ds: Dataset }, t: Target): number {
  if (t.kind === "place") return t.cell;
  const l = ctx.ds.levels[t.level];
  let best = -1;
  let bw = -1;
  for (let k = l.ptr[t.id]; k < l.ptr[t.id + 1]; k++) {
    const w = l.share[k] * ((ctx.ds.population[l.cell[k]] || 0) + 1e-9);
    if (w > bw) {
      bw = w;
      best = l.cell[k];
    }
  }
  return best;
}

export function cellPlace(ds: Dataset, c: number): string {
  const place = ds.lookup.places[ds.place[c]].replace(/, $/, "");
  if (place.startsWith("—")) return ds.lookup.regions[ds.region[c]].split(" · ")[0];
  return place.split(", ")[0];
}

export function countryOf(ds: Dataset, c: number): string {
  return ds.lookup.countries[ds.country[c]] ?? "";
}

/** Title, breadcrumb parts and population for the target. */
export function describe(ctx: AnswerCtx, t: Target): { title: string; crumb: string[]; people: number; people2050: number } {
  const { ds } = ctx;
  if (t.kind === "place") {
    const c = t.cell;
    const a2 = ctx.cellUnit.adm2[c];
    const a1 = ctx.cellUnit.adm1[c];
    const crumb = [a2 >= 0 ? ds.levels.adm2.names[a2] : "", a1 >= 0 ? ds.levels.adm1.names[a1] : "", countryOf(ds, c)];
    return {
      title: t.label ?? cellPlace(ds, c),
      crumb: dedupe(crumb),
      people: ds.population[c],
      people2050: ctx.pop2050[c],
    };
  }
  const l = ds.levels[t.level];
  const country = ds.lookup.region_countries[l.country[t.id]] ?? "";
  const parent = t.level === "adm2" ? ds.adm2Parent[t.id] : -1;
  const crumb = [l.names[t.id], parent >= 0 ? ds.levels.adm1.names[parent] : "", country];
  return {
    title: l.names[t.id],
    crumb: dedupe(crumb),
    people: unitPopulation(l, t.id, ds.population),
    people2050: unitPopulation(l, t.id, ctx.pop2050),
  };
}

function dedupe(xs: string[]): string[] {
  const out: string[] = [];
  for (const x of xs) if (x && x !== "—" && !out.includes(x)) out.push(x);
  return out;
}

// ---------------------------------------------------------------------------------------------
// Verdict

export type Tone = "worse" | "worse2" | "same" | "better";

export function verdict(delta: number): { words: string; tone: Tone } {
  if (!fin(delta)) return { words: "has no score", tone: "same" };
  if (delta <= -3) return { words: "gets less liveable", tone: "worse" };
  if (delta <= -1) return { words: "gets a little less liveable", tone: "worse2" };
  if (delta < 1) return { words: "stays about as liveable", tone: "same" };
  if (delta < 3) return { words: "gets a little more liveable", tone: "better" };
  return { words: "gets more liveable", tone: "better" };
}

// Phrases for the largest shifts: [worse, better]. Mean temperature and seasonal range are
// left out of the sentence (their meaning depends on the starting point).
const PHRASE: Record<string, [string, string]> = {
  hot_days: ["more hot days", "fewer hot days"],
  humid_heat_days: ["more dangerous humid heat", "less humid heat"],
  tropical_nights: ["warmer nights", "cooler nights"],
  frost_days: ["more frost", "fewer frosts"],
  water_stress: ["more water stress", "less water stress"],
  dry_spells: ["longer dry spells", "shorter dry spells"],
  heavy_rain: ["heavier downpours", "lighter downpours"],
  coastal_exposure: ["more coastal flooding", "less coastal flooding"],
  fire_weather: ["more fire weather", "less fire weather"],
  burned_area: ["more fire", "less fire"],
  crop_suitability: ["poorer growing conditions", "better growing conditions"],
};

// Scale of a "large" change per indicator, to rank shifts across units.
const SCALE: Record<string, number> = {
  hot_days: 30,
  humid_heat_days: 15,
  tropical_nights: 30,
  frost_days: 30,
  water_stress: 1,
  dry_spells: 15,
  heavy_rain: 30,
  coastal_exposure: 0.05,
  fire_weather: 30,
  burned_area: 1,
  crop_suitability: 1500,
  mean_temp: 2,
  annual_precip: 150,
};

export interface Shift {
  ind: IndicatorMeta;
  today: number;
  future: number;
  lo: number;
  hi: number;
  /** Positive = worse. */
  harm: number;
  size: number;
}

export function shifts(ctx: AnswerCtx, t: Target): Shift[] {
  const { ds } = ctx;
  const sb = ds.scen[ctx.scenario];
  const out: Shift[] = [];
  for (const ind of ds.manifest.indicators) {
    if (!(ind.id in SCALE) || ind.id === "pop_density") continue;
    const [r0, r1] = ind.range;
    const today = targetValue(ctx, t, field(ds.base, `${ind.id}.value`, r0, r1), ds.population);
    const future = targetValue(ctx, t, field(sb, `${ind.id}.value`, r0, r1), ctx.pop2050);
    if (!fin(today) || !fin(future)) continue;
    let lo = Number.NaN;
    let hi = Number.NaN;
    if (ind.has_ensemble && sb.has(`${ind.id}.lo`)) {
      lo = targetValue(ctx, t, field(sb, `${ind.id}.lo`, r0, r1), ctx.pop2050);
      hi = targetValue(ctx, t, field(sb, `${ind.id}.hi`, r0, r1), ctx.pop2050);
    }
    const d = future - today;
    const sign = ind.direction === "higher_is_better" ? -1 : 1;
    const harm = ind.optimum !== null ? Math.abs(future - ind.optimum) - Math.abs(today - ind.optimum) : sign * d;
    out.push({ ind, today, future, lo, hi, harm, size: Math.abs(d) / SCALE[ind.id] });
  }
  return out.sort((a, b) => b.size - a.size);
}

export function whySentence(sh: Shift[]): string {
  const worse = sh.filter((s) => s.harm > 0 && s.size >= 0.1 && PHRASE[s.ind.id]).slice(0, 3);
  const better = sh.filter((s) => s.harm < 0 && s.size >= 0.25 && PHRASE[s.ind.id]).slice(0, 2);
  const list = (xs: string[]): string => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0]);
  const cap = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);
  const parts: string[] = [];
  if (worse.length) parts.push(`${cap(list(worse.map((s) => PHRASE[s.ind.id][0])))}.`);
  if (better.length) parts.push(`${cap(list(better.map((s) => PHRASE[s.ind.id][1])))}${worse.length ? (better.length > 1 ? " help a little" : " helps a little") : ""}.`);
  return parts.join(" ") || "Little changes in the climate indicators we track.";
}

// ---------------------------------------------------------------------------------------------
// Sections

function dumbbellRow(s: Shift): string {
  const vals = [s.today, s.future, s.lo, s.hi].filter(fin);
  const lo0 = Math.min(0, ...vals);
  let max = Math.max(...vals);
  if (s.ind.units.includes("days") || s.ind.units.includes("nights")) max = Math.max(max, 30);
  const span = max - lo0 || 1;
  const x = (v: number): number => (100 * (v - lo0)) / (span * 1.08);
  const a = x(s.today);
  const b = x(s.future);
  const tone = s.harm > 0 ? "worse" : s.harm < 0 ? "better" : "same";
  const rng =
    fin(s.lo) && fin(s.hi)
      ? `<span class="rng" style="left:${x(Math.min(s.lo, s.hi)).toFixed(1)}%;width:${Math.max(0.6, Math.abs(x(s.hi) - x(s.lo))).toFixed(1)}%"></span>`
      : "";
  const unit = s.ind.units.replace("/yr", "").replace("days", "days a year");
  return `<div class="db ${tone}">
    <div class="nm">${escapeHtml(shortName(s.ind))}<small>${escapeHtml(SUBTITLE[s.ind.id] ?? "")}</small></div>
    <div class="plot" aria-hidden="true"><span class="ax"></span>${rng}
      <span class="ln" style="left:${Math.min(a, b).toFixed(1)}%;width:${Math.abs(b - a).toFixed(1)}%"></span>
      <span class="a" style="left:${a.toFixed(1)}%"></span><span class="b" style="left:${b.toFixed(1)}%"></span>
      <span class="max">${indicatorValue(s.ind, max)}</span></div>
    <div class="v">${indicatorValue(s.ind, s.today)} <i>→</i> ${indicatorValue(s.ind, s.future)} <small>${escapeHtml(unit.includes("°C") || unit.includes("mm") ? "" : unit)}</small></div>
  </div>`;
}

const SHORT: Record<string, string> = {
  hot_days: "Hot days",
  humid_heat_days: "Humid-heat days",
  tropical_nights: "Tropical nights",
  mean_temp: "Mean temperature",
  frost_days: "Frost days",
  water_stress: "Water stress",
  dry_spells: "Longest dry spell",
  annual_precip: "Annual rain",
  heavy_rain: "Heaviest 5-day rain",
  coastal_exposure: "Coastal flood exposure",
  fire_weather: "Hot-dry days",
  burned_area: "Burned area",
  crop_suitability: "Crop suitability",
};
const shortName = (ind: IndicatorMeta): string => SHORT[ind.id] ?? ind.name;

const SUBTITLE: Record<string, string> = {
  hot_days: "daily maximum above 35 °C",
  humid_heat_days: "wet-bulb temperature too high to cool down",
  tropical_nights: "nights staying above 20 °C",
  mean_temp: "scored as distance from 13 °C",
  frost_days: "nights below 0 °C",
  water_stress: "withdrawals vs renewable supply, 0–5",
  dry_spells: "longest run of dry days",
  annual_precip: "context only, not scored",
  heavy_rain: "wettest five days of the year",
  coastal_exposure: "share of land below the 100-year flood",
  fire_weather: "hot and dry at once",
  burned_area: "share of land burned a year",
  crop_suitability: "how well staple crops grow, 0–10,000",
};

export function changesSection(ctx: AnswerCtx, t: Target, sh: Shift[], name: string): string {
  const top = sh.filter((s) => s.size > 0.02).slice(0, 5);
  const rows = top.length ? top.map(dumbbellRow).join("") : `<p class="lede">The indicators we track barely move here.</p>`;
  const place = t.kind === "place" ? "here" : `in ${escapeHtml(name)} (population-weighted)`;
  return `<section class="chap" id="a-changes">
    <h2>What changes</h2>
    <p class="lede">The biggest shifts ${place} between 1995–2014 and 2041–2060, ${escapeHtml(ctx.scenLabel)}.${t.kind === "place" ? " The pale band is the spread of the eight climate models." : ""}</p>
    <div class="keyrow"><span><i class="k-a"></i>1995–2014</span><span><i class="k-b"></i>2041–2060, model median</span>${t.kind === "place" ? '<span><i class="k-r"></i>model range</span>' : ""}</div>
    ${rows}
  </section>`;
}

/** Plain-language scenario names (the SSP code stays visible next to them). */
export const SCEN_WORDS: Record<string, string> = {
  ssp245: "Current policies",
  ssp370: "High emissions",
  ssp585: "Very high emissions",
};

export interface AnalogueBrief {
  here: number;
  there: number;
  km: number;
  dir: string;
  novel: boolean;
}

export function analogueBrief(ctx: AnalogueCtx, t: Target): AnalogueBrief | null {
  const c = targetCell(ctx, t);
  if (c < 0) return null;
  const sb = ctx.ds.scen[ctx.scenario];
  const a = sb.raw("analog")[c];
  if (a < 0) return null;
  const [lat, lng] = cellToLatLng(ctx.ds.cells[c]);
  const [alat, alng] = cellToLatLng(ctx.ds.cells[a]);
  return {
    here: c,
    there: a,
    km: haversine(lat, lng, alat, alng),
    dir: compass(lat, lng, alat, alng),
    novel: sb.raw("analog_novel")[c] === 1,
  };
}
type AnalogueCtx = Pick<AnswerCtx, "ds" | "scenario">;

export function distanceText(km: number): string {
  const step = km < 100 ? 1 : km < 1000 ? 5 : 50;
  return `${(Math.round(km / step) * step).toLocaleString("en")} km`;
}

export function analogueSection(ctx: AnswerCtx, t: Target, name: string): string {
  const { ds } = ctx;
  const b = analogueBrief(ctx, t);
  if (!b) return "";
  const sb = ds.scen[ctx.scenario];
  const ind = (id: string): IndicatorMeta | undefined => ds.manifest.indicators.find((i) => i.id === id);
  const row = (id: string, bin: Bin, cell: number): string => {
    const m = ind(id);
    if (!m) return "";
    const v = field(bin, `${id}.value`, m.range[0], m.range[1])[cell];
    return `<dt>${escapeHtml(shortName(m))}</dt><dd>${indicatorValue(m, v)}</dd>`;
  };
  const ids = ["hot_days", "tropical_nights", "frost_days", "mean_temp", "annual_precip"];
  const here = cellPlace(ds, b.here);
  const there = cellPlace(ds, b.there);
  const sameCountry = countryOf(ds, b.there) === countryOf(ds, b.here);
  const subject = t.kind === "place" ? name : `${name}'s most populous area, around ${here},`;
  return `<section class="chap" id="a-analogue">
    <h2>${b.novel ? "Its 2050 climate has no close match today" : "Its 2050 climate already exists"}</h2>
    <p class="lede">The place whose climate today (1995–2014) best matches ${escapeHtml(subject)} in 2041–2060.${b.novel ? " Even the best match is far off: a climate without a close present-day equivalent." : ""}</p>
    <div class="pair">
      <div class="card future"><div class="when">2041–2060, ${escapeHtml(ctx.scenLabel)}</div><div class="pl">${escapeHtml(here)}</div>
        <dl>${ids.map((id) => row(id, sb, b.here)).join("")}</dl></div>
      <div class="bridge"><span>${distanceText(b.km)}</span><small>to the ${b.dir}${sameCountry ? "" : `, in ${escapeHtml(countryOf(ds, b.there))}`}</small></div>
      <div class="card"><div class="when">Today, 1995–2014</div><div class="pl">${escapeHtml(there)}</div>
        <dl>${ids.map((id) => row(id, ds.base, b.there)).join("")}</dl></div>
    </div>
    <button class="linkbtn" type="button" data-act="show-analogue">Show both on the map</button>
  </section>`;
}

function rate(v: number): string {
  if (!fin(v)) return "–";
  const d = Math.abs(v) < 10 ? 1 : 0;
  return `${v > 0 ? "+" : v < 0 ? "−" : "±"}${Math.abs(v).toFixed(d)}`;
}

export function migrationSection(ctx: AnswerCtx, t: Target, name: string, rho: { change: number; density: number } | null): string {
  const { ds } = ctx;
  const v = targetValue(ctx, t, ds.migration, ds.population);
  const c = targetCell(ctx, t);
  if (!fin(v) || c < 0) return "";
  const rows: [string, number][] = [[name, v]];
  if (t.kind === "region" && t.level === "adm2") {
    const p = ds.adm2Parent[t.id];
    if (p >= 0) rows.push([ds.levels.adm1.names[p], unitMean(ds.levels.adm1, p, ds.migration, ds.population)]);
  } else if (t.kind === "place") {
    const a1 = ctx.cellUnit.adm1[c];
    if (a1 >= 0) rows.push([ds.levels.adm1.names[a1], unitMean(ds.levels.adm1, a1, ds.migration, ds.population)]);
  }
  rows.push([countryOf(ds, c), ctx.countryMigration[ds.country[c]]]);
  rows.push(["World", ctx.worldMigration]);
  const max = Math.max(...rows.map(([, x]) => (fin(x) ? Math.abs(x) : 0)), 1);
  const head = v > 1 ? "People kept moving in" : v < -1 ? "People have been leaving" : "About as many left as arrived";
  const bars = rows
    .map(
      ([n, x], i) => `<div class="mbar${i === rows.length - 1 ? " world" : ""}${x < 0 ? " out" : ""}">
        <span class="n">${escapeHtml(n)}</span>
        <span class="track"><span class="t" style="${x < 0 ? "right:50%" : "left:50%"};width:${((50 * Math.abs(fin(x) ? x : 0)) / max).toFixed(1)}%"></span></span>
        <span class="val">${rate(x)}</span></div>`,
    )
    .join("");
  return `<section class="migband" id="a-migration">
    <div>
      <p class="kicker">Observed migration</p>
      <h2>${head}</h2>
      <p class="lede">Net migration 2000–2019: people who moved in minus people who moved out, per 1,000 residents each year. Observed, not projected.</p>
      ${rho ? `<p class="note">Across the world, where people moved barely tracks how their climate will change (within-country ρ = ${signedRho(rho.change)}); how dense and urban a place is tracks it more (ρ = ${signedRho(rho.density)}). Source: Niva et al. 2023.</p>` : ""}
    </div>
    <div>
      <div class="num${v < 0 ? " out" : ""}">${rate(v)}</div>
      <p class="unit">per 1,000 residents a year, ${escapeHtml(name)}</p>
      <div class="mbars">${bars}</div>
    </div>
  </section>`;
}

const signedRho = (r: number): string => (fin(r) ? `${r >= 0 ? "+" : "−"}${Math.abs(r).toFixed(2)}` : "–");

const LEVEL_FMT: Record<string, (v: number) => string> = {
  "€/m² (asking, hedonic)": (v) => `€${Math.round(v).toLocaleString("en")} per m² (asking price, houses)`,
  "£ average price (mix-adjusted)": (v) => `£${Math.round(v / 1000).toLocaleString("en")}k average home`,
  "SEK average purchase price": (v) => `${(v / 1e6).toFixed(1)} M SEK average house`,
  "¥/m² residential land": (v) => `¥${Math.round(v).toLocaleString("en")} per m² of residential land`,
  "NOK/m² detached houses (mean)": (v) => `${Math.round(v).toLocaleString("en")} NOK per m² (detached houses)`,
  "PLN/m² flats (median)": (v) => `${Math.round(v).toLocaleString("en")} PLN per m² (flats, median)`,
  "€ average price per dwelling": (v) => `€${Math.round(v / 1000).toLocaleString("en")}k average home`,
  "€/m² (median of sales)": (v) => `€${Math.round(v).toLocaleString("en")} per m² (median sale)`,
  "€ median price per dwelling": (v) => `€${Math.round(v / 1000).toLocaleString("en")}k median home`,
  "NT$/m² residential (median)": (v) => `NT$${Math.round(v).toLocaleString("en")} per m² (median sale)`,
};

export function housingSection(
  ctx: AnswerCtx,
  t: Target,
  name: string,
  rho: { change: number; migration: number; countries: number } | null,
): string {
  const { ds } = ctx;
  const h = ds.housing;
  const meta = ds.manifest.housing;
  const c = targetCell(ctx, t);
  // Coverage: share of the target's people in cells with a growth value.
  let covered = 1;
  if (t.kind === "region") {
    const l = ds.levels[t.level];
    let a = 0;
    let b = 0;
    for (let k = l.ptr[t.id]; k < l.ptr[t.id + 1]; k++) {
      const p = (l.share[k] / 65534) * (ds.population[l.cell[k]] || 0);
      b += p;
      if (fin(h.growth[l.cell[k]])) a += p;
    }
    covered = b > 0 ? a / b : 0;
  }
  const u = c >= 0 ? h.unit[c] - 1 : -1;
  const g = targetValue(ctx, t, h.growth, ds.population);
  const intro = rho
    ? `<p class="note">In the ${rho.countries} countries with local data, prices have not risen faster where the climate will change less (within-country ρ = ${signedRho(rho.change)}); they follow where people move (ρ = ${signedRho(rho.migration)}).</p>`
    : "";
  if (u < 0 || !fin(g) || covered < 0.5) {
    const countries = rho?.countries ?? new Set(meta.units.map((m) => m.iso3)).size;
    return `<section class="chap housing none" id="a-housing">
      <p class="kicker">House prices</p>
      <h2>No open local price data here yet</h2>
      <p class="lede">Local house-price series are open for ${countries} countries so far (most of Europe's large economies, North America, Japan, Korea, Australia, Mexico, Türkiye). Where a country only publishes a national index, it says nothing about this place.</p>
      ${intro}
    </section>`;
  }
  const um = meta.units[u];
  const src = meta.sources[um.source];
  const rel = targetValue(ctx, t, h.relGrowth, ds.population);
  const national = g - rel;
  const lvl = targetValue(ctx, t, h.level, ds.population);
  const relLvl = targetValue(ctx, t, h.relLevel, ds.population);
  const country = countryOf(ds, c);
  const faster = rel >= 0.15 ? "faster than" : rel <= -0.15 ? "slower than" : "in line with";
  const cum = (Math.exp((g / 100) * (um.y1 - um.y0)) - 1) * 100;
  const levelLine =
    fin(lvl) && LEVEL_FMT[um.level_unit]
      ? `<div class="hstat"><b>${fin(relLvl) ? `${relLvl.toFixed(2)}×` : "–"}</b><span>the ${escapeHtml(country)} average price level · ${escapeHtml(LEVEL_FMT[um.level_unit](lvl))}</span></div>`
      : "";
  return `<section class="chap housing" id="a-housing">
    <p class="kicker">House prices</p>
    <h2>Prices rose ${faster} the rest of ${escapeHtml(country)}</h2>
    <div class="hgrid">
      <div class="hbig"><span class="n">${g >= 0 ? "+" : "−"}${Math.abs(g).toFixed(1)}</span><span class="u">% a year, ${um.y0}–${um.y1}</span>
        <span class="sub">${cum >= 0 ? "+" : "−"}${Math.abs(cum).toFixed(0)} % in total, nominal</span></div>
      <div class="hstats">
        <div class="hstat"><b>${rel >= 0 ? "+" : "−"}${Math.abs(rel).toFixed(1)} pp</b><span>a year vs the ${escapeHtml(country)} average (${national >= 0 ? "+" : "−"}${Math.abs(national).toFixed(1)} %)</span></div>
        ${levelLine}
      </div>
    </div>
    ${intro}
    <p class="src">${escapeHtml(name)}${t.kind === "region" ? ", population-weighted" : ""}. Source: <a href="${escapeHtml(src.url)}" rel="noopener">${escapeHtml(src.name)}</a>.</p>
  </section>`;
}

/** Full indicator table (collapsed by default). */
export function numbersSection(ctx: AnswerCtx, t: Target): string {
  const { ds } = ctx;
  const sb = ds.scen[ctx.scenario];
  const rows = ds.manifest.indicators
    .map((ind) => {
      const [r0, r1] = ind.range;
      const a = targetValue(ctx, t, field(ds.base, `${ind.id}.value`, r0, r1), ds.population);
      const b = targetValue(ctx, t, field(sb, `${ind.id}.value`, r0, r1), ctx.pop2050);
      return `<tr><th scope="row" title="${escapeHtml(ind.description)}">${escapeHtml(ind.name)}${ind.in_score ? "" : ' <span class="sub">(context)</span>'}</th>
        <td class="num">${indicatorValue(ind, a)}</td><td class="num">${indicatorValue(ind, b)}</td></tr>`;
    })
    .join("");
  return `<details class="numbers chap"><summary>All indicators</summary>
    <div class="table-wrap"><table class="ind"><thead><tr><th scope="col">Indicator</th><th scope="col" class="num">${ds.manifest.baseline_period}</th><th scope="col" class="num">${ds.manifest.future_period}</th></tr></thead>
    <tbody>${rows}</tbody></table></div></details>`;
}

/** Most-populous unit of each level for every cell. */
export function cellUnits(ds: Dataset): Record<RegionLevelName, Int32Array> {
  const out = {} as Record<RegionLevelName, Int32Array>;
  for (const k of ["adm1", "adm2"] as RegionLevelName[]) {
    const l = ds.levels[k];
    const best = new Int32Array(ds.cells.length).fill(-1);
    const bw = new Float32Array(ds.cells.length);
    for (let u = 0; u < unitCount(l); u++) {
      for (let j = l.ptr[u]; j < l.ptr[u + 1]; j++) {
        const c = l.cell[j];
        if (l.share[j] > bw[c]) {
          bw[c] = l.share[j];
          best[c] = u;
        }
      }
    }
    out[k] = best;
  }
  return out;
}

/** Population-weighted net migration per country index and for the world. */
export function migrationByCountry(ds: Dataset): { country: Float32Array; world: number } {
  const n = ds.lookup.countries.length;
  const num = new Float64Array(n);
  const den = new Float64Array(n);
  let wn = 0;
  let wd = 0;
  for (let c = 0; c < ds.cells.length; c++) {
    const v = ds.migration[c];
    const p = ds.population[c];
    if (!fin(v) || !(p > 0)) continue;
    num[ds.country[c]] += v * p;
    den[ds.country[c]] += p;
    wn += v * p;
    wd += p;
  }
  const country = new Float32Array(n);
  for (let i = 0; i < n; i++) country[i] = den[i] > 0 ? num[i] / den[i] : Number.NaN;
  return { country, world: wd > 0 ? wn / wd : Number.NaN };
}

export { population };
