import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { navigateSection, sections } from "./qa-sections.mjs";
import { openDashboard } from "./qa-pages.mjs";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const base = new URL(process.env.DESIGN_QA_URL || "http://127.0.0.1:4196/");
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/mobile-folders");
const indigo = "rgb(39, 57, 140)";
async function assertArticleCentered(folder, width) {
  const offsets = await folder.evaluate(node => {
    const left = node.getBoundingClientRect().left;
    const divider = node.querySelector(".mobile-volume").getBoundingClientRect().left;
    return ["small", "b"].map(tag => {
      const range = document.createRange();
      range.selectNodeContents(node.querySelector("button:first-of-type " + tag));
      const rect = range.getBoundingClientRect();
      return (rect.left + rect.right - left - divider) / 2;
    });
  });
  assert.ok(offsets.every(n => Math.abs(n) <= 1), width + "px article label/count are off center by " + offsets.join(", ") + "px");
}
async function assertCompactOperations(page, width) {
  const strip = page.getByRole("region", { name: "운영 현황" });
  const layout = await strip.evaluate(node => {
    const items = [...node.children].map(el => el.getBoundingClientRect());
    const buttons = [...node.querySelectorAll("button")];
    const fits = () => buttons.every(b => [...b.children].filter(el => el.getClientRects().length).every(el => {
      const r = el.getBoundingClientRect(), cell = b.getBoundingClientRect();
      return r.left >= cell.left - 1 && r.right <= cell.right + 1 && el.scrollWidth <= el.clientWidth + 1;
    }));
    const fit = fits();
    const values = buttons.map(b => b.querySelector("b"));
    const original = values.map(value => value.textContent);
    values.forEach(value => { value.textContent = "미확인"; });
    const unknownFit = fits();
    const font = node.style.fontFamily;
    node.style.fontFamily = '"Malgun Gothic", "Apple SD Gothic Neo", Arial, sans-serif';
    const fallbackFit = fits();
    node.style.fontFamily = font;
    values.forEach((value, index) => { value.textContent = original[index]; });
    return {
      height: node.offsetHeight, overflow: node.scrollWidth - node.clientWidth,
      oneLine: items.every(r => Math.abs(r.top + r.height / 2 - items[0].top - items[0].height / 2) <= 1),
      touch: buttons.length === 3 && buttons.every(b => b.clientHeight >= 44 && b.clientWidth >= 44),
      fit: fit && unknownFit && fallbackFit,
    };
  });
  assert.ok(layout.height <= 48 && layout.overflow <= 1 && layout.oneLine && layout.touch && layout.fit,
    width + "px single-line operations: " + JSON.stringify(layout));
  assert.match(await strip.locator(".phone-ops-report").innerText(), /[0-3]\/3|미확인/);
}
await fs.mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH });
try {
  for (const width of [360, 390]) {
    const context = await browser.newContext({ viewport: { width, height: width === 390 ? 844 : 800 }, reducedMotion: "reduce" });
    // This check uses the bundled read-only snapshot, never collection, database writes or delivery.
    await context.route("**/*", route => {
      const req = route.request();
      return new URL(req.url()).origin === base.origin && ["GET","HEAD"].includes(req.method()) ? route.continue() : route.abort();
    });
    const page = await context.newPage();
    page.setDefaultTimeout(12000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await openDashboard(page, base, { waitUntil: "load", onRetry: () => { errors.length = 0; } });
    await page.locator(".newsroom-masthead").waitFor();
    const menu = page.getByRole("button", { name: "더보기", exact: true });
    await menu.click();
    const sheet = page.getByRole("dialog", { name: "더보기" });
    await sheet.waitFor();
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).overflowY), "hidden", "menu must lock background scroll");
    assert.deepEqual(await sheet.locator("[data-mobile-section]").evaluateAll(nodes => nodes.map(n => n.dataset.mobileSection).sort()), ["regulators", "reports", "scraps", "stocks"]);
    assert.ok(await sheet.getByRole("button", { name: "닫기" }).isVisible());
    assert.equal(await sheet.getByRole("button", { name: /운영\s*관리/ }).count(), 0);
    await page.keyboard.press("Escape");
    await page.locator('.mobile-more-trigger[aria-expanded="false"]').waitFor();
    assert.equal(await menu.getAttribute("aria-expanded"), "false");
    assert.notEqual(await page.evaluate(() => getComputedStyle(document.documentElement).overflowY), "hidden", "menu left the page locked");
    for (const { id } of sections) {
      // The dock stays visible even when the previous workspace is scrolled to the bottom.
      const moving = await page.locator(".app-shell").getAttribute("data-active-section") !== id;
      if (moving) await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await navigateSection(page, id);
      const main = page.locator(`.app-shell[data-active-section="${id}"] main.workspace:visible:not(.workspace-loading)`).first();
      const folder = main.locator("[data-mobile-folder]:visible").first();
      await folder.waitFor();
      if (id === "overview") await main.locator('.desk-priority[aria-busy="false"]').waitFor();
      await page.evaluate(() => document.fonts.ready);
      // A loading folder may be replaced between two Playwright calls. Sample the live node in one frame.
      const sample = await page.waitForFunction(section => {
        const selector = `.app-shell[data-active-section="${section}"] main.workspace:not(.workspace-loading) [data-mobile-folder]`;
        const node = [...document.querySelectorAll(selector)].find(el => el.getBoundingClientRect().width > 0);
        if (!node) return false;
        return {
          color: getComputedStyle(node).backgroundColor,
          tab: getComputedStyle(node, "::before").backgroundColor,
          marker: getComputedStyle(node, "::after").backgroundColor,
          width: node.getBoundingClientRect().width,
          overflow: document.documentElement.scrollWidth - innerWidth,
          dock: [...document.querySelectorAll(".newsroom-navigation > button")].filter(b => b.getBoundingClientRect().width).length,
        };
      }, id);
      const metrics = await sample.jsonValue();
      await sample.dispose();
      if (moving) assert.equal(await page.evaluate(() => scrollY), 0, id + " inherited the previous page offset");
      const scrollTraps = await main.evaluate(root => [...root.querySelectorAll("*")].filter(node => {
        if (!node.clientHeight || node.closest("dialog,textarea,[role=listbox]")) return false;
        const style = getComputedStyle(node);
        return /^(auto|scroll)$/.test(style.overflowY) &&
          (node.scrollHeight > node.clientHeight + 1 || style.overscrollBehaviorY !== "auto");
      }).map(node => node.className || node.tagName));
      assert.deepEqual(scrollTraps, [], id + " contains a nested vertical scroller: " + scrollTraps.join(", "));
      assert.equal(metrics.color, indigo, id);
      assert.equal(metrics.tab, indigo, id + " tab");
      assert.equal(metrics.marker, "rgb(255, 222, 0)", id + " marker");
      assert.equal(metrics.dock, 5, id + " nav");
      assert.ok(metrics.width >= width * 0.75 && metrics.overflow <= 1, id + " layout: " + JSON.stringify(metrics));
      if (id === "overview") {
        await assertArticleCentered(folder, width);
        await assertCompactOperations(page, width);
        for (const button of [".phone-ops-watch", ".phone-ops-report"]) {
          await main.locator(button).click();
          const detail = page.getByRole("dialog", { name: "운영 상세" });
          assert.deepEqual(await detail.locator("li time").allTextContents(), ["08:00", "13:00", "18:00"]);
          assert.match(await detail.innerText(), /10분 주기/);
          await detail.getByRole("button", { name: "닫기" }).click();
        }
        await main.getByRole("button", { name: /^텔레그램 발송 이력 열기/ }).click();
        await page.getByRole("dialog", { name: "텔레그램 발송 이력" }).getByRole("button", { name: "닫기" }).click();
        assert.ok(await main.isVisible(), "history close left home");
      }
      assert.equal(await main.getByRole("button", {name: /다운로드|PDF 저장|CSV 내보내기|선택 .*CSV/}).count(), 0, id + " mobile file export");
      if (id === "media") {
        const tabs = main.locator(".media-keywords [role=tab]");
        for (const tab of await tabs.all()) {
          await tab.click();
          const type = await tabs.evaluateAll(items => items.map(n => [getComputedStyle(n).fontSize, getComputedStyle(n).fontWeight]));
          assert.equal(type.length, 2);
          assert.deepEqual(type[0], type[1], "media section tab typography differs");
        }
      }
      if (id === "clipping") {
        assert.equal(await main.getByRole("button", { name: "모니터링에서 보기" }).count(), 0);
        const tabs = folder.getByRole("tab");
        assert.equal(await tabs.count(), 5);
        assert.ok(await tabs.evaluateAll(items => items.every(node =>
          node.offsetTop === items[0].offsetTop && node.scrollWidth <= node.clientWidth + 1)));
        const sort = main.getByRole("combobox", {name: "클리핑 정렬"});
        assert.ok((await sort.boundingBox()).y >= (await folder.boundingBox()).y + (await folder.boundingBox()).height);
        await tabs.last().click();
        assert.equal(await tabs.last().getAttribute("aria-selected"), "true");
        await sort.click();
        await page.getByRole("option", {name:"최신순"}).click();
        assert.equal(await sort.getAttribute("data-value"), "latest");
        await tabs.first().click();
        await sort.click();
        await page.getByRole("option", {name:"추천순"}).click();
      }
      if (id === "monitoring") {
        assert.equal(await main.locator(".monitor-check input").count(), 0);
        const dates = main.getByRole("button", { name: "조회 날짜 변경" });
        await dates.click();
        assert.ok(await main.getByLabel("시작일").isVisible());
        await dates.click();
      }
      if (id === "regulators") {
        const chips = folder.getByRole("button");
        await chips.nth(1).click();
        assert.equal(await chips.nth(1).getAttribute("aria-pressed"), "true");
        await chips.first().click();
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: path.join(out, width + "-" + id + ".png"), animations: "disabled" });
      console.log(width, id, metrics.color, "overflow=" + metrics.overflow);
    }
    await navigateSection(page, "reports");
    await page.locator(".report-workspace:visible").getByRole("button", { name: "월", exact: true }).click();
    await page.locator(".newspaper-report-sheet.monthly:visible").waitFor();
    await navigateSection(page, "overview");
    await page.locator("main.workspace:visible .mobile-action-strip").first().click();
    await page.locator('.app-shell[data-active-section="reports"] .newspaper-report-sheet.daily:visible').waitFor();
    assert.equal(await page.evaluate(() => scrollY), 0, "home report shortcut inherited its scroll offset");
    if (width === 390) {
      await page.emulateMedia({ media: "print" });
      const printed = await page.locator('.report-workspace .newspaper-masthead').first().evaluate(el => getComputedStyle(el).backgroundColor);
      assert.notEqual(printed, indigo, "mobile theme leaked into print");
      await page.emulateMedia({ media: "screen" });
      await navigateSection(page, "overview");
      for (const w of [320, 359, 389, 430, 760, 761, 1440]) {
        await page.setViewportSize({ width: w, height: 900 });
        assert.equal(await menu.isVisible(), w <= 760, "dock at width " + w);
        await page.locator(".newsroom-digital-clock").waitFor({ state: w <= 760 ? "detached" : "visible" });
        const logo = await page.locator(".newsroom-brand").evaluate(async brand => {
          const img = brand.querySelector("img");
          await img.decode();
          const style = getComputedStyle(brand);
          return { image: img.currentSrc, mask: style.maskImage, color: style.backgroundColor, label: brand.innerText.trim() };
        });
        assert.ok(logo.image.endsWith("/assets/incar-logo-white.png"));
        assert.equal(logo.label, "");
        if (w <= 760) {
          assert.ok(logo.mask.includes(logo.image), "mobile must tint the original mark, not a signature");
          assert.equal(logo.color, indigo);
        } else assert.equal(logo.mask, "none");
        const kpi = page.locator('.editorial-kpi-strip[aria-busy="false"]:visible');
        const color = await kpi.evaluate(el => getComputedStyle(el).backgroundColor);
        assert.equal(color === indigo, w <= 760, "folder at width " + w);
        assert.equal(await page.locator(".phone-ops-line").count(), w <= 760 ? 1 : 0);
        if (w <= 760) {
          await assertArticleCentered(kpi, w);
          await assertCompactOperations(page, w);
        }
      }
      await page.screenshot({ path: path.join(out, "desktop.png"), animations: "disabled" });
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
} finally { await browser.close(); }
