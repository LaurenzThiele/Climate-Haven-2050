/**
 * Colour ramp: diverging red (worse) ↔ grey midpoint ↔ blue (better), arms matched in OKLCH
 * lightness and stepped separately for the dark theme. Checked with the dataviz palette validator.
 */
export type RGB = [number, number, number];

const hex = (h: string): RGB => [
  parseInt(h.slice(1, 3), 16),
  parseInt(h.slice(3, 5), 16),
  parseInt(h.slice(5, 7), 16),
];

export const RAMPS = {
  light: {
    diverging: [
      "#721c1d", "#9d2b2c", "#de5955", "#f4b0aa", "#efefef",
      "#9dc8f7", "#338ced", "#1757ac", "#0e3d7e",
    ],
    border: "#f8faf5",
    background: "#e3e7dc",
  },
  dark: {
    diverging: [
      "#f4b0aa", "#ea8780", "#de5955", "#9d2b2c", "#383838",
      "#1757ac", "#338ced", "#6aabf1", "#9dc8f7",
    ],
    // Moss night: the map sits in the same dark green as the hero bands.
    border: "#0f1a14",
    background: "#0f1a14",
  },
} as const;

export type Theme = keyof typeof RAMPS;
/** The map's one ramp: Haven around the typical region and Change around zero both diverge. */
export function rampColors(theme: Theme): readonly string[] {
  return RAMPS[theme].diverging;
}

/** Piecewise-linear interpolation over evenly spaced stops; t in [0, 1]. */
export function interpolate(stops: readonly string[], t: number): RGB {
  const rgb = stops.map(hex);
  if (!(t >= 0)) t = 0;
  if (t > 1) t = 1;
  const x = t * (rgb.length - 1);
  const i = Math.min(Math.floor(x), rgb.length - 2);
  const f = x - i;
  const a = rgb[i];
  const b = rgb[i + 1];
  return [
    Math.round(a[0] + (b[0] - a[0]) * f),
    Math.round(a[1] + (b[1] - a[1]) * f),
    Math.round(a[2] + (b[2] - a[2]) * f),
  ];
}

export function cssGradient(stops: readonly string[]): string {
  return `linear-gradient(to right, ${stops.join(", ")})`;
}

export { hex as hexToRgb };
