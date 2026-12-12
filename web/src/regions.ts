/**
 * Administrative regions on top of the H3 cells (mirrors haven.regions.Regions): a region value is
 * the population-weighted mean of its cells, each cell weighted by the share of its people living
 * in the region. Scores stay cell-based because the climate inputs are ~25 km.
 */
import type { Dataset, RegionLevel, RegionLevelName } from "./data";

const SHARE_TOP = 65534;
// Matches the Python floor that keeps regions without people defined (area-based shares).
const POP_FLOOR = 1e-9;

export function unitCount(l: RegionLevel): number {
  return l.ptr.length - 1;
}

/** Population-weighted mean of `values` for every unit of the level (NaN cells skipped). */
export function aggregate(l: RegionLevel, values: Float32Array, pop: Float32Array): Float32Array {
  const n = unitCount(l);
  const out = new Float32Array(n);
  for (let u = 0; u < n; u++) {
    let num = 0;
    let den = 0;
    for (let k = l.ptr[u]; k < l.ptr[u + 1]; k++) {
      const c = l.cell[k];
      const v = values[c];
      if (!(v === v)) continue;
      const p = pop[c];
      const w = (l.share[k] / SHARE_TOP) * ((p === p ? p : 0) + POP_FLOOR);
      num += v * w;
      den += w;
    }
    out[u] = den > 0 ? num / den : Number.NaN;
  }
  return out;
}

/** Population of one unit (cell population split by share). */
export function unitPopulation(l: RegionLevel, u: number, pop: Float32Array): number {
  let s = 0;
  for (let k = l.ptr[u]; k < l.ptr[u + 1]; k++) s += (l.share[k] / SHARE_TOP) * (pop[l.cell[k]] || 0);
  return s;
}

/** Population-weighted mean of one unit only. */
export function unitMean(l: RegionLevel, u: number, values: Float32Array, pop: Float32Array): number {
  let num = 0;
  let den = 0;
  for (let k = l.ptr[u]; k < l.ptr[u + 1]; k++) {
    const c = l.cell[k];
    const v = values[c];
    if (!(v === v)) continue;
    const p = pop[c];
    const w = (l.share[k] / SHARE_TOP) * ((p === p ? p : 0) + POP_FLOOR);
    num += v * w;
    den += w;
  }
  return den > 0 ? num / den : Number.NaN;
}

export function unitCells(l: RegionLevel, u: number): number[] {
  return Array.from(l.cell.subarray(l.ptr[u], l.ptr[u + 1]));
}

/** The unit's cell with the most of its people (for fly-to and as a representative). */
export function mainCell(l: RegionLevel, u: number, pop: Float32Array): number {
  let best = -1;
  let bw = -1;
  for (let k = l.ptr[u]; k < l.ptr[u + 1]; k++) {
    const w = (l.share[k] / SHARE_TOP) * ((pop[l.cell[k]] || 0) + POP_FLOOR);
    if (w > bw) {
      bw = w;
      best = l.cell[k];
    }
  }
  return best;
}

export interface SearchEntry {
  label: string;
  sub: string;
  kind: "place" | RegionLevelName;
  id: number;
  pop: number;
  key: string;
}

const fold = (s: string): string =>
  s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** Search index over named places (cells), ADM1 and ADM2 units, biggest first. */
export function buildSearchIndex(ds: Dataset): SearchEntry[] {
  const out: SearchEntry[] = [];
  const country = (l: RegionLevel, u: number): string => ds.lookup.region_countries[l.country[u]] ?? "";
  for (const k of ["adm1", "adm2"] as RegionLevelName[]) {
    const l = ds.levels[k];
    for (let u = 0; u < unitCount(l); u++) {
      const name = l.names[u];
      if (!name || name === "—" || l.ptr[u + 1] === l.ptr[u]) continue;
      let sub = country(l, u);
      if (k === "adm2") {
        const p = ds.adm2Parent[u];
        if (p >= 0 && ds.levels.adm1.names[p] && ds.levels.adm1.names[p] !== name) {
          sub = `${ds.levels.adm1.names[p]}, ${sub}`;
        }
      }
      out.push({ label: name, sub, kind: k, id: u, pop: unitPopulation(l, u, ds.population), key: fold(name) });
    }
  }
  const seen = new Map<string, number>();
  for (let c = 0; c < ds.cells.length; c++) {
    const name = ds.lookup.places[ds.place[c]].replace(/, $/, "");
    if (name.startsWith("—")) continue;
    const prev = seen.get(name);
    if (prev === undefined || ds.population[c] > ds.population[prev]) seen.set(name, c);
  }
  for (const [name, c] of seen) {
    const [label, sub = ""] = name.split(", ");
    out.push({ label, sub, kind: "place", id: c, pop: ds.population[c], key: fold(label) });
  }
  out.sort((a, b) => b.pop - a.pop);
  return out;
}

/** Up to `limit` entries: prefix matches first, then word-start and substring matches. */
export function search(index: SearchEntry[], query: string, limit = 8): SearchEntry[] {
  const q = fold(query.trim());
  if (q.length < 2) return [];
  const tiers: SearchEntry[][] = [[], [], []];
  for (const e of index) {
    if (e.key.startsWith(q)) tiers[0].push(e);
    else if (e.key.includes(` ${q}`) || e.key.includes(`-${q}`)) tiers[1].push(e);
    else if (q.length >= 3 && e.key.includes(q)) tiers[2].push(e);
    if (tiers[0].length >= limit) break;
  }
  return [...tiers[0], ...tiers[1], ...tiers[2]].slice(0, limit);
}
