// Screenshots of the running app (desktop, dark, mobile) and an animated GIF of the map
// (today -> 2050 -> change). Usage: node scripts/screenshot.cjs [url] [outdir] [scale]
const { chromium, devices } = require("playwright");
const { execFileSync } = require("node:child_process");
const path = require("node:path");

const url = process.argv[2] ?? "http://localhost:5173/";
const out = process.argv[3] ?? path.resolve(__dirname, "../../docs/figures/app");
const scale = Number(process.argv[4] ?? 2);

(async () => {
  require("node:fs").mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  const shots = [
    { name: "desktop-haven-2050", hash: "view=haven&t=2050&s=ssp245&p=balanced", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale } },
    { name: "desktop-change", hash: "view=change&t=2050&s=ssp585&p=balanced", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale } },
    { name: "desktop-confidence", hash: "view=confidence&t=2050&s=ssp245&p=balanced", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale } },
    { name: "desktop-regions", hash: "view=haven&t=2050&s=ssp245&p=balanced&u=regions", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale } },
    { name: "desktop-migration", hash: "view=migration&t=today&s=ssp245&p=balanced", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale } },
    { name: "desktop-dark", hash: "view=haven&t=today&s=ssp245&p=escape_heat", ctx: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale, colorScheme: "dark" } },
    { name: "mobile", hash: "view=haven&t=2050&s=ssp245&p=balanced", ctx: { ...devices["iPhone 13"] } },
  ];
  const errors = [];
  for (const s of shots) {
    const ctx = await browser.newContext(s.ctx);
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`${s.name}: ${e.message}`));
    page.on("console", (m) => { if (m.type() === "error") errors.push(`${s.name}: ${m.text()}`); });
    await page.goto(`${url}#${s.hash}`);
    await page.waitForSelector("#loading", { state: "hidden", timeout: 60000 });
    await page.waitForTimeout(2500);
    if (s.name === "desktop-haven-2050") {
      // Select a hexagon by clicking the map (regression check for map picking).
      await page.mouse.click(700, 300);
      await page.waitForTimeout(1500);
      const picked = await page.evaluate(() => document.querySelector("#details .place")?.textContent);
      if (!picked) errors.push("clicking the map did not select a cell");
    }
    if (s.name === "desktop-regions") {
      // Search an admin-2 unit and open its details (regression check for region search).
      await page.fill("#search", "Connacht");
      await page.waitForSelector("#search-results li", { timeout: 5000 });
      await page.keyboard.press("Enter");
      await page.waitForTimeout(2000);
      const title = await page.evaluate(() => document.querySelector("#details .place")?.textContent ?? "");
      if (!title.includes("Connacht")) errors.push(`region search did not open Connacht (got "${title}")`);
    }
    await page.screenshot({ path: path.join(out, `${s.name}.png`) });
    await ctx.close();
  }
  // GIF frames: the map panel only.
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const frames = [
    "view=haven&t=today&s=ssp585&p=balanced",
    "view=haven&t=2050&s=ssp585&p=balanced",
    "view=change&t=2050&s=ssp585&p=balanced",
    "view=confidence&t=2050&s=ssp585&p=balanced",
  ];
  const tmp = path.join(out, "_frames");
  require("node:fs").mkdirSync(tmp, { recursive: true });
  for (const [k, hash] of frames.entries()) {
    await page.goto(`${url}#${hash}`);
    await page.reload();
    await page.waitForSelector("#loading", { state: "hidden", timeout: 60000 });
    await page.waitForTimeout(2500);
    // Map plus legend side by side, so each frame says what it shows.
    await page.screenshot({ path: path.join(tmp, `f${k}.png`), clip: { x: 0, y: 0, width: 1060, height: 900 } });
  }
  await ctx.close();
  execFileSync("ffmpeg", [
    "-y", "-loglevel", "error", "-framerate", "0.5", "-i", path.join(tmp, "f%d.png"),
    "-vf", "scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse",
    "-loop", "0", path.join(out, "haven-2050.gif"),
  ]);
  require("node:fs").rmSync(tmp, { recursive: true });

  await browser.close();
  if (errors.length) {
    console.error(errors.join("\n"));
    process.exit(1);
  }
  console.log("screenshots written to", out);
})();
