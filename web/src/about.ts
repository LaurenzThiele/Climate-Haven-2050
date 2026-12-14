import "@fontsource-variable/bricolage-grotesque";
import "@fontsource/figtree/400.css";
import "@fontsource/figtree/600.css";
import "@fontsource/figtree/700.css";
import "./style.css";

import type { Manifest } from "./data";
import { escapeHtml } from "./format";

async function main(): Promise<void> {
  const base = `${import.meta.env.BASE_URL}data/`;
  const m = (await (await fetch(`${base}manifest.json`)).json()) as Manifest;
  const ind = document.getElementById("ind-table");
  if (ind) {
    ind.innerHTML = `<thead><tr><th scope="col">Indicator</th><th scope="col">Theme</th><th scope="col">Units</th><th scope="col">Source</th><th scope="col">Uncertainty</th></tr></thead><tbody>${m.indicators
      .map(
        (i) =>
          `<tr><td><strong>${escapeHtml(i.name)}</strong>${i.in_score ? "" : " (context, not scored)"}<span class="sub">${escapeHtml(i.description)}</span></td><td>${escapeHtml(i.theme)}</td><td>${escapeHtml(i.units)}</td><td>${escapeHtml(i.source)}</td><td>${escapeHtml(i.range_label)}</td></tr>`,
      )
      .join("")}</tbody>`;
  }
  const src = document.getElementById("src-table");
  if (src) {
    src.innerHTML = `<thead><tr><th scope="col">Dataset</th><th scope="col">Licence</th></tr></thead><tbody>${m.attribution
      .map(
        (a) =>
          `<tr><td><a href="${escapeHtml(a.url)}" rel="noopener">${escapeHtml(a.name)}</a><span class="sub">${escapeHtml(a.citation)}</span></td><td>${escapeHtml(a.licence)}</td></tr>`,
      )
      .join("")}</tbody>`;
  }
  const findings = document.getElementById("findings-body");
  if (findings) {
    const r = await fetch(`${base}findings.html`);
    if (r.ok) findings.innerHTML = await r.text();
  }
}

main().catch((e: unknown) => console.error(e));
