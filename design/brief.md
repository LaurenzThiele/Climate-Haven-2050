# Design brief: Climate Haven 2050

Phase 1 of the project-designer process. Screenshots of the current app are in `design/screens/before-*.png` (1440 px desktop, iPhone 13).

## What it is

An open-data world map that scores how liveable the climate is in every inhabited 1,770 km² hexagon, today and around 2050, and says how sure we can be.

## Who it's for and the first ten seconds

- **Curious readers** who arrive from the README, a post or a news link. They want to see where their own place stands and whether it gets better or worse. First ten seconds: a map that already answers "where is good, where is getting worse", plus a search box for their town.
- **People weighing a move**, whether real or day-dreaming. They want rankings, a comparison and the honest caveat.
- **Researchers, journalists and reviewers.** They want the method, the sources and the uncertainty, and they distrust anything that looks like marketing.

The question in the title sets the tone: *Where on Earth will life be most stable and liveable around 2050, and how sure can we be?*

## The job of each page

| Page | Job |
|---|---|
| `index.html`, the map app | Explore: choose what the map shows (Haven score, Change, Confidence, Migration), the period, the scenario and the weighting. Read rankings. Open a place, region or district and read its numbers. |
| `about.html`, Methodology & data | Explain and earn trust: key findings, the three views, the data, the indicators, the uncertainty, the analogues, the limitations, sources and licences. |
| README / docs | The case study on GitHub. Not part of the redesign, but its figures and GIF come from the app. |

## What must stay

- **The data colour ramps** (`web/src/colors.ts`) and their light and dark steps. Each one is validated for colour-vision deficiency and contrast:
  - haven: sequential blue;
  - change: red ↔ grey ↔ blue;
  - confidence: sequential orange;
  - migration: brown ↔ grey ↔ teal.
  Chrome colours must not compete with them. The current accent (#2370cd) is a step of the Haven ramp, so buttons and selected cells read as data. A new accent has to sit outside blue, red, orange, brown and teal, or be ink-only.
- Every control, URL hash parameter (`view t s p u r`), search behaviour, keyboard navigation, ranking type, details panel, the tests and the < 20 MB data budget.
- The map is the subject. Nothing may cover more of it than today on desktop.
- No logo, brand fonts or photography exist. The favicon is a blue hexagon.

## Content inventory

Real content to design with:
- Title and question (above).
- View hints: "Higher = more liveable climate (0–100, relative to all inhabited land today and in 2050)" and "Observed net migration 2000–2019 … Not a projection".
- Presets with one-line descriptions: Balanced, Escape the heat, Water security, Coastal safety.
- Scenario labels: SSP2-4.5 "Intermediate emissions; roughly current-policy trajectory", SSP3-7.0, SSP5-8.5.
- Rankings: top places such as Cayambe (Ecuador, Combined 83) and Ros Comain (Ireland, 80); regions; countries; largest declines.
- Details: Connacht, Ireland: Haven today 69, Haven 2050 70, Change +1, Confidence 95 %, net migration +6.1 ‰/yr, and a 15-indicator table.
- Findings (docs/findings.md):
  - 94–96 % of people live where the score falls.
  - Half the world's population needs to go more than 300 km to find its 2050 climate today.
  - At least 7 of 8 models agree on the direction for 76 % of people.
- Migration (docs/migration.md): within-country ρ ≈ 0. Arrivals in the fastest-declining fifth run +0.85 ‰/yr above the world mean.
- 15 open data sources with licences.

Gaps:
- No imagery, and none should be invented. The map and its hexagons are the imagery.
- No testimonials or users, which is correct: none should be added.

## Character

Measured, planetary, plain-spoken, honest about doubt, calm rather than alarmist, careful like a survey, open.

These come from the project itself: it is an atlas built from model ensembles, it answers "how sure can we be?" in every number, and it shows its sources.

## Category look

These are from memory; I didn't run a web search for this brief. Neighbours: Probable Futures, Climate Central's coastal risk maps, First Street's Risk Factor, NYT and ProPublica climate-migration explainers, Copernicus climate atlases.

What they share:
- A dark basemap or full-bleed map with a red-to-yellow heat ramp.
- Alarm framing: "how hot will it get", danger reds, countdowns.
- Big scroll-telling headlines over the map.
- Rounded white control cards floating over the map, usually in a system sans.
- Science atlases go the other way: dense, grey, form-like control panels.

Climate Haven should stand apart in two ways. First, it frames things around *where life stays good*, a haven, rather than doom. Second, it makes uncertainty a visible, designed element instead of a footnote.

## Audit of the current app

**Keep:**
- Three-column layout on desktop: controls, map, rankings and details.
- Data ramps and legends.
- Segmented controls as a pattern for 2–4 options (radio semantics, keyboard support).
- The details panel's tile row plus indicator table.
- Plain, specific copy with real numbers.
- The light and dark themes.

**Generic or broken** (checked against `slop-check.md` and `ui-rules.md`):
- System font for every word, with no voice. The title has the same weight as a form.
- Spaced-capital eyebrows on every group ("MAP SHOWS", "PERIOD", "EMISSIONS SCENARIO", "WHAT MATTERS TO YOU", "INDICATORS"), which is template chrome. Labels should be sentence case.
- One spacing value everywhere. "Map units" sits directly under the previous hint with no gap (visible in `before-desktop-regions.png`). Groups don't read as groups.
- The accent is the data blue (see above). The selected preset, links, focus ring and the Haven ramp all share one hue.
- Five stacked control groups of equal weight. The most important choice, *what the map shows*, looks the same as the scenario or the units.
- Details tiles: four equal boxes with spaced capitals. "One hero metric with support, never a row of equal stats." For a place, the story is today → 2050, plus confidence.
- Rankings table: dense and good, but the selected row and the numbers have no typographic hierarchy (medium-weight metrics, tabular figures).
- Mobile: the map takes the first screen and the controls follow as a long form. There is no way to change the view without scrolling away from the map. The search placeholder is cut off ("Find a place, region or di").
- The loading state is a bare line of text.
- `about.html` is a long single column of default-styled prose.

## Assumptions

You weren't asked; the most reasonable reading is noted here instead.
- **Scope** is the whole web app (map page and about page), not the README.
- The redesign keeps all behaviour and the data ramps. It changes chrome, type, layout and mobile structure.
- **Fonts**: Google Fonts are allowed. They are a single external request, and the app already fetches basemap tiles.
