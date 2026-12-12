/** Population-weighted rankings, mirroring haven.score.pipeline.rankings. */
import type { Dataset } from "./data";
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
}

export type RankKind = "places" | "regions" | "countries" | "declines";

function cellRow(ds: Dataset, s: Scores, c: number): RankRow {
  const place = ds.lookup.places[ds.place[c]].replace(/, $/, "");
  return {
    label: place.startsWith("—") ? ds.lookup.countries[ds.country[c]] : place,
    sub: ds.lookup.countries[ds.country[c]],
    combined: s.combined[c],
    haven: s.haven[c],
    havenToday: s.havenToday[c],
    change: s.change[c],
    population: ds.population[c],
    cell: c,
  };
}

function groupRows(ds: Dataset, s: Scores, key: Uint16Array, names: string[]): RankRow[] {
  const n = names.length;
  const pop = new Float64Array(n);
  const acc = { combined: new Float64Array(n), haven: new Float64Array(n), today: new Float64Array(n), change: new Float64Array(n) };
  const wsum = { combined: new Float64Array(n), haven: new Float64Array(n), today: new Float64Array(n), change: new Float64Array(n) };
  const best = new Int32Array(n).fill(-1);
  for (let c = 0; c < key.length; c++) {
    const g = key[c];
    const p = ds.population[c];
    pop[g] += p;
    if (best[g] < 0 || p > ds.population[best[g]]) best[g] = c;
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

export function rank(ds: Dataset, s: Scores, kind: RankKind): RankRow[] {
  const rc = ds.manifest.rankings;
  const byCombined = (a: RankRow, b: RankRow) => b.combined - a.combined;
  if (kind === "places" || kind === "declines") {
    const rows: RankRow[] = [];
    for (let c = 0; c < ds.cells.length; c++) {
      if (ds.population[c] >= rc.min_population && s.combined[c] === s.combined[c]) {
        rows.push(cellRow(ds, s, c));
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
  if (kind === "regions") {
    return groupRows(ds, s, ds.region, ds.lookup.regions)
      .filter((r) => r.population >= rc.min_population)
      .sort(byCombined)
      .slice(0, rc.top_n);
  }
  return groupRows(ds, s, ds.country, ds.lookup.countries)
    .filter((r) => r.population >= rc.min_country_population)
    .sort(byCombined);
}
