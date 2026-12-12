/** Loading and decoding of the pipeline's web export (see pipeline/src/haven/export/web.py). */

export type Dtype = "u8" | "u16" | "u32" | "i32" | "f32";

export interface FieldSpec {
  offset: number;
  length: number;
  dtype: Dtype;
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
  licence: string;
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
  attribution: { name: string; licence: string; url: string }[];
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

  raw(name: string): Typed {
    const f = this.fields[name];
    if (!f) throw new Error(`missing field ${name}`);
    switch (f.dtype) {
      case "u8":
        return new Uint8Array(this.buf, f.offset, f.length);
      case "u16":
        return new Uint16Array(this.buf, f.offset, f.length);
      case "u32":
        return new Uint32Array(this.buf, f.offset, f.length);
      case "i32":
        return new Int32Array(this.buf, f.offset, f.length);
      case "f32":
        return new Float32Array(this.buf, f.offset, f.length);
    }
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
  regions: string[];
  places: string[];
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
  scen: Record<string, Bin>;
  countries: GeoJSON.FeatureCollection;
}

export function h3FromPair(lo: number, hi: number): string {
  return hi.toString(16) + lo.toString(16).padStart(8, "0");
}

type Fetcher = (path: string) => Promise<Response>;

export async function loadDataset(baseUrl: string, fetcher: Fetcher = fetch): Promise<Dataset> {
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
  const [cellsBuf, ctxBuf, lookup, baseBuf, countries, ...scenBufs] = await Promise.all([
    get(f.cells).then((r) => r.arrayBuffer()),
    get(f.context).then((r) => r.arrayBuffer()),
    get(f.lookup).then((r) => r.json() as Promise<Lookup>),
    get(f.base).then((r) => r.arrayBuffer()),
    get(f.countries).then((r) => r.json() as Promise<GeoJSON.FeatureCollection>),
    ...scenIds.map((s) => get(f[s]).then((r) => r.arrayBuffer())),
  ]);
  const pairs = new Uint32Array(cellsBuf);
  const cells = new Array<string>(manifest.n_cells);
  for (let i = 0; i < manifest.n_cells; i++) cells[i] = h3FromPair(pairs[2 * i], pairs[2 * i + 1]);
  const ctx = new Bin(ctxBuf, manifest.fields.context);
  const scen: Record<string, Bin> = {};
  scenIds.forEach((s, k) => {
    scen[s] = new Bin(scenBufs[k], manifest.fields[s]);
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
    countries,
  };
}
