/** Number formatting helpers. */
import type { IndicatorMeta } from "./data";

export const pct = (v: number, digits = 0): string =>
  v === v ? `${(v * 100).toFixed(digits)} %` : "–";

export const score100 = (v: number): string => (v === v ? (v * 100).toFixed(0) : "–");

export function signed(v: number, digits = 1): string {
  if (!(v === v)) return "–";
  const s = v.toFixed(digits);
  return v > 0 ? `+${s}` : s.replace("-", "−");
}

export function population(p: number): string {
  if (p >= 1e9) return `${(p / 1e9).toFixed(2)} bn`;
  if (p >= 1e6) return `${(p / 1e6).toFixed(1)} M`;
  if (p >= 1e3) return `${(p / 1e3).toFixed(0)} k`;
  return p.toFixed(0);
}

export function indicatorValue(ind: IndicatorMeta, v: number): string {
  if (!(v === v)) return "–";
  switch (ind.units) {
    case "share of land":
      return `${(v * 100).toFixed(1)} %`;
    case "index 0–10,000":
      return v.toFixed(0);
    case "score 0–5":
      return v.toFixed(2);
    case "°C":
      return `${v.toFixed(1)} °C`;
    case "mm":
    case "mm/yr":
      return `${v.toFixed(0)} mm`;
    default:
      return v < 10 ? v.toFixed(1) : v.toFixed(0);
  }
}

export function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string,
  );
}

/** Net migration rate, e.g. "+4.2 per 1,000 a year". */
export function migrationText(v: number): string {
  if (!(v === v)) return "no data";
  const d = Math.abs(v) < 10 ? 1 : 0;
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)} per 1,000 a year`;
}
