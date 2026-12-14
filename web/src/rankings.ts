/**
 * Rankings weighted by 2050 population (per scenario), mirroring haven.score.pipeline.rankings.
 * `pop` is the scenario's 2050 population per cell.
 */
import type { Dataset } from "./data";
import { aggregate, mainCell, unitPopulation } from "./regions";
import type { Scores } from "./score";

export interface RankRow {
  label: string;
  sub: string;
  combined: number;
  haven: number;
  havenToday: number;
  change: number;
  population: number;
  /** Representative cell (most populous) for fly-to. */
  cell: number;
  /** ADM1 unit for region rows. */
  region?: number;
}

export type RankKind = "places" | "regions" | "countries" | "declines";

function cellRow(ds: Dataset, s: Scores, c: number, pop: Float32Array): RankRow {
  const place = ds.lookup.places[ds.place[c]].replace(/, $/, "");
  return {
    label: place.startsWith("—") ? ds.lookup.countries[ds.country[c]] : place,
    sub: ds.lookup.countries[ds.country[c]],
    combined: s.combined[c],
    haven: s.haven[c],
    havenToday: s.havenToday[c],
    change: s.change[c],
    population: pop[c],
    cell: c,
  };
}

function groupRows(
  s: Scores,
  key: Uint16Array,
  names: string[],
  popOf: Float32Array,
): RankRow[] {
  const n = names.length;
  const pop = new Float64Array(n);
  const acc = { combined: new Float64Array(n), haven: new Float64Array(n), today: new Float64Array(n), change: new Float64Array(n) };
  const wsum = { combined: new Float64Array(n), haven: new Float64Array(n), today: new Float64Array(n), change: new Float64Array(n) };
  const best = new Int32Array(n).fill(-1);
  for (let c = 0; c < key.length; c++) {
    const g = key[c];
    const p = popOf[c];
    pop[g] += p;
    if (best[g] < 0 || p > popOf[best[g]]) best[g] = c;
    const vals = { combined: s.combined[c], haven: s.haven[c], today: s.havenToday[c], change: s.change[c] };
    for (const k of Object.keys(vals) as (keyof typeof vals)[]) {
      const v = vals[k];
      if (v === v && p > 0) {
        acc[k][g] += v * p;
        wsum[k][g] += p;
      }
    }
  }
  const rows: RankRow[] = [];
  for (let g = 0; g < n; g++) {
    if (best[g] < 0 || wsum.combined[g] <= 0) continue;
    const [label, sub = ""] = names[g].split(" · ");
    rows.push({
      label,
      sub,
      combined: acc.combined[g] / wsum.combined[g],
      haven: acc.haven[g] / wsum.haven[g],
      havenToday: acc.today[g] / wsum.today[g],
      change: acc.change[g] / wsum.change[g],
      population: pop[g],
      cell: best[g],
    });
  }
  return rows;
}

export function rank(ds: Dataset, s: Scores, kind: RankKind, pop: Float32Array): RankRow[] {
  const rc = ds.manifest.rankings;
  const byCombined = (a: RankRow, b: RankRow) => b.combined - a.combined;
  if (kind === "places" || kind === "declines") {
    const rows: RankRow[] = [];
    for (let c = 0; c < ds.cells.length; c++) {
      if (pop[c] >= rc.min_population && s.combined[c] === s.combined[c]) {
        rows.push(cellRow(ds, s, c, pop));
      }
    }
    rows.sort(kind === "places" ? byCombined : (a, b) => a.change - b.change);
    // Several cells can share the nearest named place; list each place once (its best cell).
    const seen = new Set<string>();
    const out: RankRow[] = [];
    for (const r of rows) {
      const named = !ds.lookup.places[ds.place[r.cell]].startsWith("—");
      const key = `${r.label}|${r.sub}`;
      if (named && seen.has(key)) continue;
      seen.add(key);
      out.push(r);
      if (out.length >= rc.top_n) break;
    }
    return out;
  }
  if (kind === "regions") return regionRows(ds, s, pop).filter((r) => r.population >= rc.min_population).sort(byCombined).slice(0, rc.top_n);
  return groupRows(s, ds.country, ds.lookup.countries, pop)
    .filter((r) => r.population >= rc.min_country_population)
    .sort(byCombined);
}

/** geoBoundaries ADM1 regions: cells split by population share (mirrors score.pipeline.region_table). */
function regionRows(ds: Dataset, s: Scores, pop: Float32Array): RankRow[] {
  const l = ds.levels.adm1;
  const comb = aggregate(l, s.combined, pop);
  const haven = aggregate(l, s.haven, pop);
  const today = aggregate(l, s.havenToday, pop);
  const change = aggregate(l, s.change, pop);
  const rows: RankRow[] = [];
  for (let u = 0; u < comb.length; u++) {
    if (!(comb[u] === comb[u])) continue;
    rows.push({
      label: l.names[u],
      sub: ds.lookup.region_countries[l.country[u]] ?? "",
      combined: comb[u],
      haven: haven[u],
      havenToday: today[u],
      change: change[u],
      population: unitPopulation(l, u, pop),
      cell: mainCell(l, u, pop),
      region: u,
    });
  }
  return rows;
}
