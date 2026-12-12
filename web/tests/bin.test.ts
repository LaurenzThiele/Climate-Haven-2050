/** Storage transforms of the exported binaries (byte shuffle, delta, offset bounds). */
import { describe, expect, it } from "vitest";

import { Bin, type FieldSpec } from "../src/data";

function shuffle(bytes: Uint8Array, size: number): Uint8Array {
  const n = bytes.length / size;
  const out = new Uint8Array(bytes.length);
  for (let i = 0; i < n; i++) for (let b = 0; b < size; b++) out[b * n + i] = bytes[i * size + b];
  return out;
}

describe("Bin", () => {
  it("undoes delta + shuffle on u32 fields, wrapping", () => {
    const cells = new Uint32Array([5, 4_000_000_000, 4_000_000_007, 3, 9]);
    const d = new Uint32Array(cells.length);
    for (let i = 0; i < cells.length; i++) d[i] = (cells[i] - (i ? cells[i - 1] : 0)) >>> 0;
    const buf = shuffle(new Uint8Array(d.buffer), 4).buffer;
    const fields: Record<string, FieldSpec> = {
      cells: { offset: 0, length: 5, dtype: "u32", enc: ["delta", "shuffle"] },
    };
    const bin = new Bin(buf as ArrayBuffer, fields);
    expect(Array.from(bin.raw("cells"))).toEqual(Array.from(cells));
    expect(bin.raw("cells")).toBe(bin.raw("cells")); // cached
  });

  it("reconstructs 8-bit bounds from offsets to the 16-bit value", () => {
    const value = new Uint16Array([0, 32767, 65534, 65535]);
    const r = Array.from(value, (v) => Math.floor((v * 254 + 32767) / 65534));
    const lo = [0, 120, 250, 255];
    const stored = new Uint8Array(lo.map((c, i) => (((r[i] - c) % 256) + 256) % 256));
    const buf = new ArrayBuffer(12);
    new Uint8Array(buf).set(shuffle(new Uint8Array(value.buffer), 2), 0);
    new Uint8Array(buf).set(stored, 8);
    const bin = new Bin(buf, {
      "x.value": { offset: 0, length: 4, dtype: "u16", enc: ["shuffle"] },
      "x.lo": { offset: 8, length: 4, dtype: "u8", ref: { field: "x.value", sign: -1 } },
    });
    expect(Array.from(bin.raw("x.value"))).toEqual(Array.from(value));
    expect(Array.from(bin.raw("x.lo"))).toEqual(lo);
  });
});
