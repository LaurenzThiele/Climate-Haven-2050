/**
 * Colour ramps. Sequential = one hue light→dark (stepped separately for the dark theme);
 * diverging = red (worse) ↔ grey midpoint ↔ blue (better), arms matched in OKLCH lightness.
 * Ramps were checked with the dataviz palette validator (monotone lightness, single hue; each
 * migration arm also clears 2:1 at its light end).
 */
export type RGB = [number, number, number];

const hex = (h: string): RGB => [
  parseInt(h.slice(1, 3), 16),
  parseInt(h.slice(3, 5), 16),
  parseInt(h.slice(5, 7), 16),
];

export const RAMPS = {
  light: {
    // Haven: blue, light (low) → dark (high).
    haven: ["#e3effd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"],
    // Confidence: orange, light (models split) → dark (all agree).
    confidence: ["#fbe9e1", "#fad8c9", "#f1b499", "#e68c64", "#da6222", "#b94a00", "#953900", "#6b2800"],
    diverging: [
      "#721c1d", "#9d2b2c", "#de5955", "#f4b0aa", "#efefef",
      "#9dc8f7", "#338ced", "#1757ac", "#0e3d7e",
    ],
    // Migration: brown (people leave) ↔ grey ↔ teal (people arrive); no better/worse reading.
    migration: [
      "#6b350a", "#9a5214", "#c07a2c", "#dba566", "#efefef",
      "#6dbfae", "#2a9d8f", "#137a70", "#0b4f49",
    ],
    // House-price growth relative to the country: pink (slower) ↔ grey ↔ green (faster).
    housing: [
      "#8e0152", "#c51b7d", "#de77ae", "#f1b6da", "#efefef",
      "#b8e186", "#7fbc41", "#4d9221", "#276419",
    ],
    land: "#d3d9cb",
    border: "#f8faf5",
    background: "#e3e7dc",
  },
  dark: {
    // Dark theme: low values recede into the surface, high values are brightest.
    haven: ["#14243a", "#0e3d7e", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"],
    confidence: ["#2e1d14", "#6b2800", "#953900", "#b94a00", "#da6222", "#e68c64", "#f1b499", "#fad8c9"],
    diverging: [
      "#f4b0aa", "#ea8780", "#de5955", "#9d2b2c", "#383838",
      "#1757ac", "#338ced", "#6aabf1", "#9dc8f7",
    ],
    migration: [
      "#dba566", "#c07a2c", "#9a5214", "#6b350a", "#383838",
      "#0b4f49", "#137a70", "#2a9d8f", "#6dbfae",
    ],
    housing: [
      "#f1b6da", "#de77ae", "#c51b7d", "#8e0152", "#383838",
      "#276419", "#4d9221", "#7fbc41", "#b8e186",
    ],
    // Moss night: the map sits in the same dark green as the hero bands.
    land: "#1f2b24",
    border: "#0f1a14",
    background: "#0f1a14",
  },
} as const;

export type Theme = keyof typeof RAMPS;
export type RampName = "haven" | "confidence" | "diverging" | "migration" | "housing";

export function rampColors(theme: Theme, name: RampName): readonly string[] {
  return RAMPS[theme][name];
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
