/**
 * Browser re-implementation of the scoring model (pipeline/src/haven/score/model.py).
 * Inputs are the exported per-indicator normalised scores (0–1, pooled percentile ranks);
 * the parity test (tests/parity.test.ts) checks the result against Python reference scores.
 */
import type { Dataset, IndicatorMeta } from "./data";

export interface Scores {
  havenToday: Float32Array;
  haven: Float32Array;
  change: Float32Array;
  combined: Float32Array;
}

/** Per-indicator weights: each theme's weight split equally among its scored indicators. */
export function themeWeights(
  indicators: IndicatorMeta[],
  weights: Record<string, number>,
): Float64Array {
  const counts: Record<string, number> = {};
  for (const i of indicators) counts[i.theme] = (counts[i.theme] ?? 0) + 1;
  const w = new Float64Array(indicators.map((i) => (weights[i.theme] ?? 0) / counts[i.theme]));
  const sum = w.reduce((a, b) => a + b, 0);
  if (sum <= 0) throw new Error("weights sum to zero");
  return w.map((x) => x / sum);
}

/** NaN-aware weighted mean over indicators. */
export function weightedScore(norms: Float32Array[], w: Float64Array): Float32Array {
  const n = norms[0].length;
  const out = new Float32Array(n);
  for (let c = 0; c < n; c++) {
    let num = 0;
    let den = 0;
    for (let k = 0; k < norms.length; k++) {
      const v = norms[k][c];
      if (v === v && w[k] > 0) {
        num += v * w[k];
        den += w[k];
      }
    }
    out[c] = den > 0 ? num / den : Number.NaN;
  }
  return out;
}

/** Mid-rank percentile (ties averaged) of each finite value among all finite values. */
export function percentileRank(values: Float32Array): Float32Array {
  const idx: number[] = [];
  for (let i = 0; i < values.length; i++) if (values[i] === values[i]) idx.push(i);
  idx.sort((a, b) => values[a] - values[b]);
  const out = new Float32Array(values.length).fill(Number.NaN);
  const m = idx.length;
  let i = 0;
  while (i < m) {
    let j = i;
    while (j + 1 < m && values[idx[j + 1]] === values[idx[i]]) j++;
    const rank = (i + j) / 2 + 1; // average 1-based rank
    const p = (rank - 0.5) / m;
    for (let k = i; k <= j; k++) out[idx[k]] = p;
    i = j + 1;
  }
  return out;
}

export class Scorer {
  readonly indicators: IndicatorMeta[];
  private readonly today: Float32Array[];
  private readonly future: Record<string, Float32Array[]>;

  constructor(private readonly ds: Dataset) {
    this.indicators = ds.manifest.indicators.filter((i) => i.in_score);
    this.today = this.indicators.map((i) => ds.base.unit(`${i.id}.norm`));
    this.future = {};
  }

  score(
    scenario: string,
    weights: Record<string, number>,
    adaptiveStrength = 0,
  ): Scores {
    const w = themeWeights(this.indicators, weights);
    const havenToday = weightedScore(this.today, w);
    // The scenario must be loaded (Dataset.loadScenario) before it is scored.
    this.future[scenario] ??= this.indicators.map((i) => this.ds.scen[scenario].unit(`${i.id}.norm`));
    const haven = weightedScore(this.future[scenario], w);
    const n = haven.length;
    const change = new Float32Array(n);
    for (let c = 0; c < n; c++) change[c] = haven[c] - havenToday[c];
    const pr = percentileRank(change);
    const { haven: bh, change: bc } = this.ds.manifest.blend;
    const combined = new Float32Array(n);
    const ac = this.ds.adaptive;
    for (let c = 0; c < n; c++) {
      let v = (bh * haven[c] + bc * pr[c]) / (bh + bc);
      if (adaptiveStrength > 0) {
        const a = ac[c] === ac[c] ? ac[c] : 0.5;
        v *= 1 - adaptiveStrength + adaptiveStrength * a;
      }
      combined[c] = v;
    }
    return { havenToday, haven, change, combined };
  }
}
