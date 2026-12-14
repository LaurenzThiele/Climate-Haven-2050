/** Loading and decoding of the pipeline's web export (see pipeline/src/haven/export/web.py). */

import type { Topology } from "topojson-specification";

export type Dtype = "u8" | "u16" | "u32" | "i32" | "f32";

export interface FieldSpec {
  offset: number;
  length: number;
  dtype: Dtype;
  /** Storage transforms applied in order by the exporter ("delta", then "shuffle"). */
  enc?: ("delta" | "shuffle")[];
  /** 8-bit bound stored as a wrapping offset from the 8-bit code of a 16-bit value field. */
  ref?: { field: string; sign: number };
}

const BYTES: Record<Dtype, number> = { u8: 1, u16: 2, u32: 4, i32: 4, f32: 4 };

function view(buf: ArrayBuffer, dtype: Dtype, offset: number, length: number): Typed {
  switch (dtype) {
    case "u8":
      return new Uint8Array(buf, offset, length);
    case "u16":
      return new Uint16Array(buf, offset, length);
    case "u32":
      return new Uint32Array(buf, offset, length);
    case "i32":
      return new Int32Array(buf, offset, length);
    case "f32":
      return new Float32Array(buf, offset, length);
  }
}

/** Undo the exporter's byte shuffle (all first bytes, then all second bytes, …). */
export function unshuffle(src: Uint8Array, size: number): ArrayBuffer {
  const n = src.length / size;
  const out = new Uint8Array(src.length);
  for (let b = 0; b < size; b++) {
    const base = b * n;
    for (let i = 0; i < n; i++) out[i * size + b] = src[base + i];
  }
  return out.buffer;
}

export interface IndicatorMeta {
  id: string;
  name: string;
  theme: string;
  units: string;
  direction: string;
  optimum: number | null;
  in_score: boolean;
  description: string;
  range: [number, number];
  source: string;
  has_ensemble: boolean;
  range_label: string;
}

export interface ScenarioMeta {
  id: string;
  label: string;
  description?: string;
}

export interface Preset {
  label: string;
  description: string;
  weights: Record<string, number>;
}

export interface Manifest {
  version: number;
  n_cells: number;
  h3_resolution: number;
  scenarios: ScenarioMeta[];
  models: string[];
  baseline_period: string;
  future_period: string;
  indicators: IndicatorMeta[];
  themes: string[];
  presets: Record<string, Preset>;
  default_preset: string;
  blend: { haven: number; change: number };
  rankings: {
    top_n: number;
    min_population: number;
    min_country_population: number;
    top_share: number;
  };
  files: Record<string, string>;
  fields: Record<string, Record<string, FieldSpec>>;
  sizes: Record<string, number>;
  attribution: { name: string; licence: string; url: string; citation: string }[];
}

export type Typed = Uint8Array | Uint16Array | Uint32Array | Int32Array | Float32Array;

export class Bin {
  constructor(
    private readonly buf: ArrayBuffer,
    private readonly fields: Record<string, FieldSpec>,
  ) {}

  has(name: string): boolean {
    return name in this.fields;
  }

  private readonly cache = new Map<string, Typed>();

  /** The field's values, with storage transforms undone (decoded once, then cached). */
  raw(name: string): Typed {
    const hit = this.cache.get(name);
    if (hit) return hit;
    const f = this.fields[name];
    if (!f) throw new Error(`missing field ${name}`);
    const enc = f.enc ?? [];
    let out: Typed;
    if (enc.includes("shuffle")) {
      const size = BYTES[f.dtype];
      const src = new Uint8Array(this.buf, f.offset, f.length * size);
      out = view(unshuffle(src, size), f.dtype, 0, f.length);
    } else {
      out = view(this.buf, f.dtype, f.offset, f.length);
    }
    if (enc.includes("delta")) {
      const copy = out.slice() as Uint16Array | Uint32Array;
      const mask = f.dtype === "u16" ? 0xffff : 0xffffffff;
      let acc = 0;
      for (let i = 0; i < copy.length; i++) {
        acc = ((acc + copy[i]) & mask) >>> 0;
        copy[i] = acc;
      }
      out = copy;
    }
    if (f.ref) {
      const value = this.raw(f.ref.field);
      const sign = f.ref.sign;
      const codes = new Uint8Array(out.length);
      for (let i = 0; i < codes.length; i++) {
        const v = value[i];
        if (v === 65535) {
          codes[i] = 255;
        } else {
          const r = Math.floor((v * 254 + 32767) / 65534);
          codes[i] = (((r + sign * out[i]) % 256) + 256) % 256;
        }
      }
      out = codes;
    }
    this.cache.set(name, out);
    return out;
  }

  /** Decode a quantised field (top code = missing) linearly onto [lo, hi]. */
  decode(name: string, lo: number, hi: number): Float32Array {
    const codes = this.raw(name);
    const top = codes instanceof Uint16Array ? 65535 : 255;
    const out = new Float32Array(codes.length);
    const span = (hi - lo) / (top - 1);
    for (let i = 0; i < codes.length; i++) {
      const c = codes[i];
      out[i] = c === top ? Number.NaN : lo + c * span;
    }
    return out;
  }

  /** Decode a 0–1 normalised Uint8 field. */
  unit(name: string): Float32Array {
    return this.decode(name, 0, 1);
  }
}

export interface Lookup {
  countries: string[];
  /** "Region · Country" of each ADM1 unit (index = ADM1 id), plus a trailing "—". */
  regions: string[];
  places: string[];
  region_countries: string[];
  adm1: string[];
  adm2: string[];
}

export type RegionLevelName = "adm1" | "adm2";

/** Cells of each unit (CSR) and the share of each cell's people living in it. */
export interface RegionLevel {
  ptr: Uint32Array;
  cell: Uint32Array;
  /** share × 65534 */
  share: Uint16Array;
  country: Uint16Array;
  names: string[];
}

export interface Dataset {
  manifest: Manifest;
  /** H3 indexes as hex strings, in table order. */
  cells: string[];
  population: Float32Array;
  country: Uint16Array;
  region: Uint16Array;
  place: Uint16Array;
  adaptive: Float32Array;
  lookup: Lookup;
  base: Bin;
  /** Scenarios loaded so far; `loadScenario` fetches the others on demand. */
  scen: Record<string, Bin>;
  loadScenario: (id: string) => Promise<Bin>;
  levels: Record<RegionLevelName, RegionLevel>;
  /** ADM1 parent of each ADM2 unit (-1 unknown). */
  adm2Parent: Int32Array;
  /** ADM1 outlines (TopoJSON, object "adm1", property r = unit index). */
  adm1Topo: Topology;
  /** Loads the ADM2 outlines (TopoJSON, object "adm2") on first use; they are only drawn zoomed in. */
  adm2Topo: () => Promise<Topology>;
}

function once<T>(fn: () => Promise<T>): () => Promise<T> {
  let p: Promise<T> | undefined;
  return () => (p ??= fn());
}

export function h3FromPair(lo: number, hi: number): string {
  return hi.toString(16) + lo.toString(16).padStart(8, "0");
}

type Fetcher = (path: string) => Promise<Response>;

/**
 * Loads everything the first screen needs, with one scenario (`first`, else the first in the
 * manifest). The others (~4 MB each) are fetched with `loadScenario` when wanted.
 */
export async function loadDataset(
  baseUrl: string,
  fetcher: Fetcher = fetch,
  first?: string,
): Promise<Dataset> {
  // Assets are stored gzip-compressed (static hosts do not compress binary files). Some servers
  // (e.g. Vite's dev server) add Content-Encoding for *.gz and the browser decompresses already,
  // so sniff the gzip magic bytes instead of trusting the file name.
  const get = async (p: string): Promise<Response> => {
    const r = await fetcher(`${baseUrl}${p}`);
    if (!r.ok) throw new Error(`failed to load ${p}: ${r.status}`);
    const buf = new Uint8Array(await r.arrayBuffer());
    if (buf.length > 2 && buf[0] === 0x1f && buf[1] === 0x8b) {
      return new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip")));
    }
    return new Response(buf);
  };
  const manifest = (await (await get("manifest.json")).json()) as Manifest;
  const f = manifest.files;
  const scenIds = manifest.scenarios.map((s) => s.id);
  const scen: Record<string, Bin> = {};
  const pending: Record<string, Promise<Bin>> = {};
  const loadScenario = (id: string): Promise<Bin> =>
    (pending[id] ??= get(f[id])
      .then((r) => r.arrayBuffer())
      .then((buf) => (scen[id] = new Bin(buf, manifest.fields[id]))));
  const firstId = first && scenIds.includes(first) ? first : scenIds[0];
  const [cellsBuf, ctxBuf, lookup, baseBuf, regBuf, adm1Topo] = await Promise.all([
    get(f.cells).then((r) => r.arrayBuffer()),
    get(f.context).then((r) => r.arrayBuffer()),
    get(f.lookup).then((r) => r.json() as Promise<Lookup>),
    get(f.base).then((r) => r.arrayBuffer()),
    get(f.regions).then((r) => r.arrayBuffer()),
    get(f.adm1).then((r) => r.json() as Promise<Topology>),
    loadScenario(firstId),
  ]);
  const pairs = new Uint32Array(cellsBuf);
  const cells = new Array<string>(manifest.n_cells);
  for (let i = 0; i < manifest.n_cells; i++) cells[i] = h3FromPair(pairs[2 * i], pairs[2 * i + 1]);
  const ctx = new Bin(ctxBuf, manifest.fields.context);
  const rb = new Bin(regBuf, manifest.fields.regions);
  const level = (k: RegionLevelName): RegionLevel => ({
    ptr: rb.raw(`${k}.ptr`) as Uint32Array,
    cell: rb.raw(`${k}.cell`) as Uint32Array,
    share: rb.raw(`${k}.share`) as Uint16Array,
    country: rb.raw(`${k}.country`) as Uint16Array,
    names: lookup[k],
  });
  return {
    manifest,
    cells,
    population: ctx.raw("population") as Float32Array,
    country: ctx.raw("country") as Uint16Array,
    region: ctx.raw("region") as Uint16Array,
    place: ctx.raw("place") as Uint16Array,
    adaptive: ctx.unit("adaptive"),
    lookup,
    base: new Bin(baseBuf, manifest.fields.base),
    scen,
    loadScenario,
    levels: { adm1: level("adm1"), adm2: level("adm2") },
    adm2Parent: rb.raw("adm2.adm1") as Int32Array,
    adm1Topo,
    adm2Topo: once(() => get(f.adm2).then((r) => r.json() as Promise<Topology>)),
  };
}
