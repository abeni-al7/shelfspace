// Records a walkthrough video of shelfspace with Playwright (live site, no key needed).
// Usage: node scripts/record-demo.mjs  (needs playwright or @playwright/test installed)  ->  demo/*.webm
import { chromium } from "@playwright/test";

const BASE = process.env.BASE_URL ?? "https://shelfspace-wss5.onrender.com";
const size = { width: 1440, height: 900 };
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: size, recordVideo: { dir: "demo", size } });
const page = await context.newPage();
const pause = (ms = 1600) => page.waitForTimeout(ms);
async function caption(text) {
  await page.evaluate((t) => {
    let el = document.getElementById("demo-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "demo-caption";
      Object.assign(el.style, {
        position: "fixed", left: "50%", bottom: "28px", transform: "translateX(-50%)", zIndex: "99999",
        background: "#1b1a17", color: "#f7f7f3", padding: "12px 22px", borderRadius: "0",
        font: "600 20px 'Libre Franklin', system-ui, sans-serif", maxWidth: "82vw", textAlign: "center", pointerEvents: "none",
      });
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}
const smooth = async (sel, block = "start") => {
  await page.locator(sel).first().evaluate((el, b) => el.scrollIntoView({ behavior: "smooth", block: b }), block);
  await pause(1000);
};

// Wake the free instance off camera.
const warm = await context.request.get(BASE + "/readyz", { timeout: 120000 });
if (!warm.ok()) throw new Error("service not ready");
await page.goto(BASE + "/");
await page.locator(".block").first().waitFor({ timeout: 60000 });
await pause(600);
await caption("shelfspace: sponsored placements in ecommerce search, drawn like a newspaper ad dummy");
await pause(4500);
await caption("Each search runs an auction: score = bid × expected click rate × relevance");
await pause(4500);
await caption("The margin notes show why each slot won and what it pays (second price, plus one cent)");
await pause(5000);
await page.locator(".act-click").first().click();
await page.locator(".stamp").first().waitFor();
await caption("Click the ad: the advertiser is charged the second price, from a signed token");
await pause(4500);
await page.locator(".act-again").first().click();
await pause(800);
await caption("Send the same click again (a flaky network retry): seen before, not charged");
await pause(4500);
await smooth(".ratebook");
await caption("The rate book: exact spend per advertiser; the tick shows where even pacing should be now");
await pause(5500);
await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
await pause(900);
await page.getByRole("button", { name: "running shoes" }).click();
await page.waitForLoadState("networkidle");
await pause(800);
await caption("Sandals cover half of \"running shoes\" (relevance 0.50), but a $1.20 bid still beats 25¢ trail shoes at 1.00");
await pause(5500);
await page.goto(BASE + "/api/docs");
await page.waitForLoadState("networkidle");
await pause(800);
await caption("FastAPI service: search, impression and click events, campaigns, health and readiness");
await pause(4500);
await page.goto(BASE + "/metrics");
await pause(800);
await caption("Prometheus metrics, with alert rules and a Grafana dashboard in the repo");
await pause(4500);
await page.goto("https://github.com/abeni-al7/shelfspace#numbers-ci-stability-run-47555752596-5-dec-2026");
await page.waitForLoadState("domcontentloaded");
await pause(1500);
await caption("CI stability test: ~890 req/s on one process, 0 errors, 0 over budget, spend in Postgres matches exactly");
await pause(6000);
await page.goto(BASE + "/");
await page.locator(".block").first().waitFor({ timeout: 60000 });
await caption("Live: shelfspace-wss5.onrender.com · Code: github.com/abeni-al7/shelfspace");
await pause(4000);
await context.close();
await browser.close();
