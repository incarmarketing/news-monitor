import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { sections, expectedSection, validateSectionState } from "./qa-sections.mjs";
import { openDashboard } from "./qa-pages.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");

const DEFAULT_URL = "https://incarmarketing.github.io/news-monitor/dashboard.html";
const baseUrl = process.env.DESIGN_QA_URL || DEFAULT_URL;
const outDir = process.env.DESIGN_QA_OUT || ".qa/design";

const viewports = [
  { name: "desktop", width: 1440, height: 1100 },
  { name: "tablet", width: 900, height: 1180 },
  { name: "mobile", width: 390, height: 844 },
];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function sectionUrl(sectionId) {
  const url = new URL(baseUrl);
  url.searchParams.set("section", sectionId);
  url.searchParams.set("qa", Date.now().toString());
  return url.toString();
}

async function ensureDir(dir) {
  await fs.mkdir(dir, { recursive: true });
}

async function measureLayout(page) {
  return page.evaluate(() => {
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const doc = document.documentElement;
    const body = document.body;
    const isIntentionallyClipped = (element, rect) => {
      let ancestor = element.parentElement;
      while (ancestor && ancestor !== body) {
        const style = window.getComputedStyle(ancestor);
        const ancestorRect = ancestor.getBoundingClientRect();
        const clipsHorizontally = /^(auto|scroll|hidden|clip)$/.test(style.overflowX);
        if (
          clipsHorizontally &&
          (rect.left < ancestorRect.left - 2 || rect.right > ancestorRect.right + 2)
        ) {
          return true;
        }
        if (
          style.position === "fixed" &&
          (ancestorRect.right <= 0 || ancestorRect.left >= viewportWidth)
        ) {
          return true;
        }
        ancestor = ancestor.parentElement;
      }
      return false;
    };
    const horizontalScroll = Math.max(doc.scrollWidth, body?.scrollWidth || 0) - viewportWidth;
    const visibleElements = Array.from(document.querySelectorAll("body *")).filter((element) => {
      const rect = element.getBoundingClientRect();
      const style = window.getComputedStyle(element);
      return rect.width > 1 &&
        rect.height > 1 &&
        style.display !== "none" &&
        style.visibility !== "hidden" &&
        style.opacity !== "0";
    });

    const offscreen = visibleElements
      .map((element) => {
        const rect = element.getBoundingClientRect();
        return {
          tag: element.tagName.toLowerCase(),
          className: String(element.className || "").slice(0, 120),
          text: String(element.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120),
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          top: Math.round(rect.top),
          width: Math.round(rect.width),
          intentionallyClipped: isIntentionallyClipped(element, rect),
        };
      })
      .filter((item) => item.top < viewportHeight * 3 && (item.left < -2 || item.right > viewportWidth + 2))
      .filter((item) => !item.intentionallyClipped)
      .filter((item) => !/recharts-tooltip|tooltip|toast|dialog/.test(item.className))
      .map(({ intentionallyClipped: _intentionallyClipped, ...item }) => item)
      .slice(0, 12);

    const textOverflow = visibleElements
      .filter((element) => {
        const style = window.getComputedStyle(element);
        const text = String(element.textContent || "").trim();
        if (!text || text.length < 4) return false;
        if (["svg", "path", "canvas"].includes(element.tagName.toLowerCase())) return false;
        if (style.overflowX === "visible" && style.whiteSpace !== "nowrap") return false;
        return element.scrollWidth > element.clientWidth + 3;
      })
      .map((element) => ({
        tag: element.tagName.toLowerCase(),
        className: String(element.className || "").slice(0, 120),
        text: String(element.textContent || "").replace(/\s+/g, " ").trim().slice(0, 120),
        clientWidth: element.clientWidth,
        scrollWidth: element.scrollWidth,
      }))
      .slice(0, 12);

    return {
      viewportWidth,
      scrollWidth: Math.max(doc.scrollWidth, body?.scrollWidth || 0),
      horizontalScroll,
      offscreen,
      textOverflow,
    };
  });
}

async function run() {
  await ensureDir(outDir);
  const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
  const results = [];
  let failed = false;

  try {
    for (const viewport of viewports) {
      const context = await browser.newContext({
        viewport: { width: viewport.width, height: viewport.height },
        deviceScaleFactor: viewport.name === "mobile" ? 2 : 1,
      });
      const page = await context.newPage();
      let pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      page.setDefaultTimeout(45_000);

      for (const section of sections) {
        pageErrors = [];
        const url = sectionUrl(section.id);
        await openDashboard(page, url, { timeout: 60_000, onRetry: () => { pageErrors = []; } });
        await page.locator(`.app-shell[data-active-section="${expectedSection(section.id, viewport.width)}"]`).waitFor();
        await page.waitForLoadState("networkidle", { timeout: 30_000 }).catch(() => {});
        await sleep(1200);

        const metrics = await measureLayout(page);
        const state = await page.evaluate(() => ({
          actual: document.querySelector(".app-shell")?.dataset.activeSection,
          visibleText: [...document.querySelectorAll("main.workspace")]
            .filter((element) => element.getBoundingClientRect().width > 0)
            .map((element) => element.innerText).join(" "),
        }));
        const renderFailures = validateSectionState({ requested: section.id, width: viewport.width, ...state, errors: pageErrors });
        const screenshotPath = path.join(outDir, `${viewport.name}-${section.name}.png`);
        await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });

        const status = metrics.horizontalScroll > 6 || metrics.offscreen.length || renderFailures.length ? "fail" : "ok";
        if (status === "fail") failed = true;
        results.push({
          viewport: viewport.name,
          section: section.name,
          status,
          screenshotPath,
          metrics,
          renderFailures,
        });
      }

      await context.close();
    }
  } finally {
    await browser.close();
  }

  const summaryPath = path.join(outDir, "summary.json");
  await fs.writeFile(summaryPath, JSON.stringify({ baseUrl, generatedAt: new Date().toISOString(), results }, null, 2));

  for (const item of results) {
    const marker = item.status === "ok" ? "OK" : "FAIL";
    console.log(`${marker} ${item.viewport}/${item.section} scroll=${item.metrics.horizontalScroll}`);
    if (item.metrics.offscreen.length) {
      console.log(JSON.stringify(item.metrics.offscreen, null, 2));
    }
  }

  if (failed) {
    console.error(`Design QA failed. See ${summaryPath} and screenshots for details.`);
    process.exit(1);
  }
}

run().catch((error) => {
  console.error(error);
  process.exit(1);
});
