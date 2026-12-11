import { describe, expect, it } from "vitest";

import { h3FromPair } from "../src/data";
import { percentileRank, themeWeights, weightedScore } from "../src/score";

describe("scoring primitives", () => {
  it("percentileRank uses mid-ranks and averages ties", () => {
    const pr = percentileRank(new Float32Array([3, 1, 2, 2, Number.NaN]));
    // ranks: 1 -> 1, 2,2 -> 2.5, 3 -> 4 ; p = (rank - 0.5) / 4
    expect(Array.from(pr.slice(0, 4))).toEqual([0.875, 0.125, 0.5, 0.5]);
    expect(Number.isNaN(pr[4])).toBe(true);
  });

  it("themeWeights splits a theme equally and normalises", () => {
    const inds = [
      { theme: "heat" },
      { theme: "heat" },
      { theme: "water" },
    ] as Parameters<typeof themeWeights>[0];
    const w = themeWeights(inds, { heat: 0.5, water: 0.5 });
    expect(Array.from(w)).toEqual([0.25, 0.25, 0.5]);
    expect(() => themeWeights(inds, { heat: 0, water: 0 })).toThrow();
  });

  it("weightedScore renormalises over available indicators", () => {
    const a = new Float32Array([1, Number.NaN]);
    const b = new Float32Array([0, 0.5]);
    const s = weightedScore([a, b], new Float64Array([0.5, 0.5]));
    expect(s[0]).toBeCloseTo(0.5);
    expect(s[1]).toBeCloseTo(0.5);
  });

  it("h3FromPair rebuilds the hex index", () => {
    // 0x8428309ffffffff -> hi 0x08428309, lo 0xffffffff
    expect(h3FromPair(0xffffffff, 0x08428309)).toBe("8428309ffffffff");
  });
});
