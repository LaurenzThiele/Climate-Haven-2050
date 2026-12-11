// Screenshots of the running app (desktop + mobile). Usage: node scripts/screenshot.cjs [url] [outdir] [scale]
const { chromium, devices } = require("playwright");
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
      // Open a ranking row to populate the details panel.
      await page.click("#rank-table tbody tr");
      await page.waitForTimeout(2000);
    }
    await page.screenshot({ path: path.join(out, `${s.name}.png`) });
    await ctx.close();
  }
  await browser.close();
  if (errors.length) {
    console.error(errors.join("\n"));
    process.exit(1);
  }
  console.log("screenshots written to", out);
})();
