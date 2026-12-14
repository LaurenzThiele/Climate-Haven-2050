import { describe, expect, it } from "vitest";

import type { RegionLevel } from "../src/data";
import { type SearchEntry, aggregate, mainCell, search, unitMean, unitPopulation } from "../src/regions";

// 3 cells × 2 units: cell 0 all in A, cell 1 split 25/75, cell 2 all in B (mirrors test_regions.py).
const T = 65534;
const level: RegionLevel = {
  ptr: new Uint32Array([0, 2, 4]),
  cell: new Uint32Array([0, 1, 1, 2]),
  share: new Uint16Array([T, Math.round(0.25 * T), Math.round(0.75 * T), T]),
  country: new Uint16Array([0, 0]),
  names: ["A", "B"],
};
const pop = new Float32Array([100, 400, 50]);

describe("region aggregation", () => {
  it("splits population by share", () => {
    expect(unitPopulation(level, 0, pop)).toBeCloseTo(200, 1);
    expect(unitPopulation(level, 1, pop)).toBeCloseTo(350, 1);
  });

  it("takes population-weighted means", () => {
    const out = aggregate(level, new Float32Array([1, 0, 3]), pop);
    expect(out[0]).toBeCloseTo(0.5, 4);
    expect(out[1]).toBeCloseTo(150 / 350, 4);
    expect(unitMean(level, 1, new Float32Array([1, 0, 3]), pop)).toBeCloseTo(out[1], 6);
  });

  it("skips NaN cells", () => {
    const out = aggregate(level, new Float32Array([Number.NaN, 2, Number.NaN]), pop);
    expect(out[0]).toBeCloseTo(2, 6);
    expect(out[1]).toBeCloseTo(2, 6);
  });

  it("stays defined without people", () => {
    const out = aggregate(level, new Float32Array([1, 2, 3]), new Float32Array(3));
    expect(Number.isFinite(out[0]) && Number.isFinite(out[1])).toBe(true);
  });

  it("picks the cell holding most of the unit's people", () => {
    expect(mainCell(level, 1, pop)).toBe(1);
  });
});

describe("search", () => {
  const e = (label: string, pop: number): SearchEntry => ({
    label,
    sub: "",
    kind: "adm2",
    id: 0,
    pop,
    key: label.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(),
  });
  const index = [e("São Paulo", 12e6), e("Paulo Afonso", 1e5), e("New Paris", 5e3), e("Parisot", 1e3)];

  it("ignores accents and ranks prefix matches first", () => {
    expect(search(index, "sao").map((h) => h.label)).toEqual(["São Paulo"]);
    expect(search(index, "paulo").map((h) => h.label)).toEqual(["Paulo Afonso", "São Paulo"]);
  });

  it("matches word starts and needs two characters", () => {
    expect(search(index, "paris").map((h) => h.label)).toEqual(["Parisot", "New Paris"]);
    expect(search(index, "p")).toEqual([]);
  });
});
