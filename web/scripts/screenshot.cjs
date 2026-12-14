// The README GIF of the running app: landing, the answer for a place, the Haven 2050 map and the
// Change map under each scenario. Also regression checks: search opens a place and a district (also
// on a phone), a map click opens an answer, and the page logs no errors.
// Usage: node scripts/screenshot.cjs [url] [outdir]
const { chromium, devices } = require("playwright");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const url = process.argv[2] ?? "http://localhost:5173/";
const out = process.argv[3] ?? path.resolve(__dirname, "../../screenshots");
const desk = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 };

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
  const browser = await chromium.launch();
  const errors = [];
  const track = (page, name) => {
    page.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(`${name}: ${m.text()}`);
    });
  };
  const tmp = path.join(out, "_frames");
  fs.rmSync(tmp, { recursive: true, force: true });
  fs.mkdirSync(tmp, { recursive: true });
  let k = 0;
  const frame = (page) => page.screenshot({ path: path.join(tmp, `f${k++}.png`) });

  // GIF frames, all at 1440 × 900: landing, the answer for a place, then the map.
  let ctx = await browser.newContext(desk);
  let page = await ctx.newPage();
  track(page, "landing");
  await open(page);
  await frame(page);
  await find(page, "#search-hero input", "Phoenix");
  if (!(await title(page)).startsWith("Phoenix")) errors.push(`search did not open Phoenix (got "${await title(page)}")`);
  await frame(page);

  // A district from search.
  await find(page, "#search-top input", "Connacht");
  if (!(await title(page)).includes("Connacht")) errors.push(`search did not open Connacht (got "${await title(page)}")`);
  await ctx.close();

  // Map views with the explore card, so each frame says what it shows.
  ctx = await browser.newContext(desk);
  page = await ctx.newPage();
  track(page, "explore");
  for (const hash of [
    "m=explore&view=haven&s=ssp245&p=balanced",
    "m=explore&view=change&s=ssp245&p=balanced",
    "m=explore&view=change&s=ssp370&p=balanced",
    "m=explore&view=change&s=ssp585&p=balanced",
  ]) {
    await open(page, hash);
    await page.evaluate(() => {
      for (const id of ["ranks", "weights"]) document.getElementById(id)?.removeAttribute("open");
    });
    await frame(page);
  }
  // A map click must open an answer.
  await page.mouse.click(900, 300);
  await page.waitForTimeout(2000);
  if (!(await title(page))) errors.push("clicking the map did not open an answer");
  await ctx.close();

  // Phone: search must open an answer.
  ctx = await browser.newContext({ ...devices["iPhone 13"] });
  page = await ctx.newPage();
  track(page, "mobile");
  await open(page);
  await find(page, "#search-hero input", "Munich");
  if (!(await title(page)).startsWith("Munich")) errors.push(`phone search did not open Munich (got "${await title(page)}")`);
  await ctx.close();

  execFileSync("ffmpeg", [
    "-y", "-loglevel", "error", "-framerate", "0.4", "-i", path.join(tmp, "f%d.png"),
    "-vf", "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160[p];[b][p]paletteuse",
    "-loop", "0", path.join(out, "climate-haven-2050.gif"),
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
