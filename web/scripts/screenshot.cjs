// Screenshots of the running app (landing, answers, explore views, mobile) and an animated GIF
// of the map (today -> 2050 -> change). Also regression checks: a map click opens an answer,
// search opens a district, and the page logs no errors.
// Usage: node scripts/screenshot.cjs [url] [outdir] [scale]
const { chromium, devices } = require("playwright");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const url = process.argv[2] ?? "http://localhost:5173/";
const out = process.argv[3] ?? path.resolve(__dirname, "../../docs/figures/app");
const scale = Number(process.argv[4] ?? 2);
const desk = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: scale };

async function open(page, hash = "") {
  await page.goto(`${url}${hash ? `#${hash}` : ""}`);
  await page.reload();
  await page.waitForSelector("#loading", { state: "hidden", timeout: 90000 });
  await page.waitForTimeout(2000);
}

async function find(page, input, query) {
  await page.fill(input, query);
  await page.waitForSelector("li[data-i]", { timeout: 5000 });
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
}

const title = (page) => page.evaluate(() => document.querySelector(".verdict h1")?.textContent ?? "");

(async () => {
  fs.mkdirSync(out, { recursive: true });
  for (const f of fs.readdirSync(out)) if (f.endsWith(".png")) fs.rmSync(path.join(out, f));
  const browser = await chromium.launch();
  const errors = [];
  const track = (page, name) => {
    page.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(`${name}: ${m.text()}`);
    });
  };

  // Landing.
  let ctx = await browser.newContext(desk);
  let page = await ctx.newPage();
  track(page, "landing");
  await open(page);
  await page.screenshot({ path: path.join(out, "landing.png") });

  // Answer for a searched place, top and the migration and housing sections.
  await find(page, "#search-hero input", "Phoenix");
  if (!(await title(page)).startsWith("Phoenix")) errors.push(`search did not open Phoenix (got "${await title(page)}")`);
  await page.screenshot({ path: path.join(out, "answer-place.png") });
  for (const id of ["a-changes", "a-migration", "a-housing"]) {
    await page.evaluate((id) => document.getElementById(id)?.scrollIntoView(), id);
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(out, `answer-${id.slice(2)}.png`) });
  }

  // A district from search.
  await find(page, "#search-top input", "Connacht");
  if (!(await title(page)).includes("Connacht")) errors.push(`search did not open Connacht (got "${await title(page)}")`);
  await page.screenshot({ path: path.join(out, "answer-region.png") });
  await ctx.close();

  // Explore views; a map click must open an answer.
  ctx = await browser.newContext(desk);
  page = await ctx.newPage();
  track(page, "explore");
  for (const view of ["change", "haven", "confidence", "migration", "housing"]) {
    await open(page, `m=explore&view=${view}&t=2050&s=ssp245&p=balanced`);
    await page.screenshot({ path: path.join(out, `explore-${view}.png`) });
  }
  await page.mouse.click(900, 300);
  await page.waitForTimeout(2000);
  if (!(await title(page))) errors.push("clicking the map did not open an answer");
  await ctx.close();

  // Phone.
  ctx = await browser.newContext({ ...devices["iPhone 13"] });
  page = await ctx.newPage();
  track(page, "mobile");
  await open(page);
  await page.screenshot({ path: path.join(out, "mobile-landing.png") });
  await find(page, "#search-hero input", "Munich");
  await page.screenshot({ path: path.join(out, "mobile-answer.png") });
  await ctx.close();

  // GIF frames: the map with the explore card, so each frame says what it shows.
  ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  page = await ctx.newPage();
  const frames = [
    "m=explore&view=haven&t=today&s=ssp585&p=balanced",
    "m=explore&view=haven&t=2050&s=ssp585&p=balanced",
    "m=explore&view=change&t=2050&s=ssp585&p=balanced",
    "m=explore&view=confidence&t=2050&s=ssp585&p=balanced",
  ];
  const tmp = path.join(out, "_frames");
  fs.mkdirSync(tmp, { recursive: true });
  for (const [k, hash] of frames.entries()) {
    await open(page, hash);
    await page.evaluate(() => {
      for (const id of ["ranks", "weights"]) document.getElementById(id)?.removeAttribute("open");
    });
    await page.screenshot({ path: path.join(tmp, `f${k}.png`), clip: { x: 0, y: 64, width: 1440, height: 760 } });
  }
  await ctx.close();
  execFileSync("ffmpeg", [
    "-y", "-loglevel", "error", "-framerate", "0.5", "-i", path.join(tmp, "f%d.png"),
    "-vf", "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse",
    "-loop", "0", path.join(out, "haven-2050.gif"),
  ]);
  fs.rmSync(tmp, { recursive: true });

  await browser.close();
  // WebGL driver notices are not app errors.
  const real = errors.filter((e) => !/GL Driver Message|GPU stall|luma\.gl|coordinates are malformed/.test(e));
  if (real.length) {
    console.error(real.join("\n"));
    process.exit(1);
  }
  console.log("screenshots written to", out);
})();
