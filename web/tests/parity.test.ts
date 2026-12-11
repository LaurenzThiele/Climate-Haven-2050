/**
 * Parity between the browser scoring model and the Python pipeline: the exported reference
 * Combined scores (computed in Python, 16-bit quantised) must match the TypeScript result.
 */
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { loadDataset } from "../src/data";
import { Scorer } from "../src/score";

const DATA = resolve(__dirname, "../public/data/");

const fileFetch = async (p: string): Promise<Response> =>
  new Response(await readFile(resolve(DATA, p)));

describe("parity with Python reference scores", async () => {
  const ds = await loadDataset("", fileFetch);
  const scorer = new Scorer(ds);
  const m = ds.manifest;

  for (const s of m.scenarios) {
    for (const [pid, preset] of Object.entries(m.presets)) {
      it(`${pid} / ${s.id}`, () => {
        const ref = ds.scen[s.id].unit(`ref.${pid}.combined`);
        const out = scorer.score(s.id, preset.weights).combined;
        const diffs: number[] = [];
        for (let c = 0; c < ref.length; c++) {
          const a = ref[c];
          const b = out[c];
          expect(Number.isNaN(a)).toBe(Number.isNaN(b));
          if (a === a) diffs.push(Math.abs(a - b));
        }
        diffs.sort((x, y) => x - y);
        const p99 = diffs[Math.floor(diffs.length * 0.99)];
        // Inputs are 16-bit quantised; residual differences come from tie-breaking in the
        // percentile rank of Change.
        expect(p99).toBeLessThan(0.002);
        expect(diffs[diffs.length - 1]).toBeLessThan(0.01);
      });
    }
  }

  it("haven today matches", () => {
    const ref = ds.scen[m.scenarios[0].id].unit("ref.haven_today");
    const out = scorer.score(m.scenarios[0].id, m.presets[m.default_preset].weights).havenToday;
    let worst = 0;
    for (let c = 0; c < ref.length; c++) if (ref[c] === ref[c]) worst = Math.max(worst, Math.abs(ref[c] - out[c]));
    expect(worst).toBeLessThan(1e-3);
  });
});
