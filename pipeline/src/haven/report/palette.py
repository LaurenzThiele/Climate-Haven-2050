"""Colour ramps shared with the web app (``web/src/colors.ts``, light theme)."""

from __future__ import annotations

from matplotlib.colors import LinearSegmentedColormap

HAVEN = ["#e3effd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
CONFIDENCE = [
    "#fbe9e1",
    "#fad8c9",
    "#f1b499",
    "#e68c64",
    "#da6222",
    "#b94a00",
    "#953900",
    "#6b2800",
]
# Red (worse) ↔ neutral grey ↔ blue (better), arms matched in OKLCH lightness.
DIVERGING = [
    "#721c1d",
    "#9d2b2c",
    "#de5955",
    "#f4b0aa",
    "#efefef",
    "#9dc8f7",
    "#338ced",
    "#1757ac",
    "#0e3d7e",
]

# Brown (people leave) ↔ grey ↔ teal (people arrive): direction without a better/worse reading.
MIGRATION = [
    "#6b350a",
    "#9a5214",
    "#c07a2c",
    "#dba566",
    "#efefef",
    "#6dbfae",
    "#2a9d8f",
    "#137a70",
    "#0b4f49",
]


def cmap(name: str) -> LinearSegmentedColormap:
    stops = {
        "haven": HAVEN,
        "confidence": CONFIDENCE,
        "diverging": DIVERGING,
        "migration": MIGRATION,
    }[name]
    return LinearSegmentedColormap.from_list(f"haven_{name}", stops)
