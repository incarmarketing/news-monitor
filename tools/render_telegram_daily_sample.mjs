// Photograph the exact cover published for this edition; no independent article selection.
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { createRequire } from "node:module";

const root = new URL("../", import.meta.url);
const read = path => readFile(new URL(path, root));
const [requested, destination, ...options] = process.argv.slice(2);
const fileIndex = options.indexOf("--report-file");
const isPeriod = requested === "--period";
async function resolveEdition() {
  if (isPeriod) {
    if (fileIndex < 0 || !destination) throw new Error("Expected a local period report and card directory");
    const html = (await readFile(options[fileIndex + 1], "utf8")).replaceAll("\r\n", "\n");
    const stamp = html.match(/<!-- period-edition:([a-f0-9]{64}) -->/)?.[1];
    const edition = html.match(/data-edition="((?:weekly|monthly)-[\d-]+(?:to-[\d-]+)?)"/)?.[1];
    if (!stamp || !edition) throw new Error("Missing period edition identity");
    await mkdir(destination, { recursive: true });
    return { html, edition, output: join(destination, stamp + ".png") };
  }
  const edition = requested;
  if (!/^\d{4}-\d{2}-\d{2}-(08|13|18)$/.test(edition) || !destination) throw new Error("Expected edition and output PNG");
  const report = JSON.parse(await read(`data/daily/${edition}.json`));
  if (`${report.date}-${report.window?.slot}` !== edition || !report.timestamp) throw new Error("Invalid archive identity");
  const stamp = createHash("sha256").update([report.date, report.window.slot, report.timestamp].join("|")).digest("hex");
  let html;
  if (fileIndex >= 0) {
    if (!options[fileIndex + 1]) throw new Error("Missing report file");
    html = await readFile(options[fileIndex + 1], "utf8");
  } else {
    const url = new URL(`reports/daily/${edition}.html`, "https://incarmarketing.github.io/news-monitor/");
    url.searchParams.set("edition", stamp);
    const response = await fetch(url, { signal: AbortSignal.timeout(15000) });
    if (!response.ok) throw new Error(`Published edition unavailable: ${response.status}`);
    html = await response.text();
  }
  if (!html.includes(`<!-- daily-edition:${stamp} -->`)) throw new Error("Report does not match archive revision");
  return { html, edition, output: destination };
}
const { html, edition, output } = await resolveEdition();

const require = createRequire(import.meta.url);
const runtime = ".qa/telegram-fonts/node_modules";
const fontRoot = existsSync(new URL(runtime + "/pretendard", root)) ? runtime : "frontend/node_modules";
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "../" + runtime + "/playwright");
const face = async (name, weight, path) =>
  `@font-face{font-family:${name};font-weight:${weight};src:url(data:font/${path.split(".").pop()};base64,${(await read(path)).toString("base64")})}`;
const fonts = [
  await face("EditionSerif", 800, `${runtime}/@fontsource/nanum-myeongjo/files/nanum-myeongjo-korean-800-normal.woff2`),
  ...await Promise.all([["Regular", 400], ["SemiBold", 600], ["ExtraBold", 800]].map(([file, weight]) =>
    face("EditionSans", weight, `${fontRoot}/pretendard/dist/web/static/woff/Pretendard-${file}.woff`))),
].join("\n");
const browser = await chromium.launch({ headless: true, channel: process.env.PLAYWRIGHT_CHANNEL || "chrome" });
try {
  const page = await browser.newPage({ viewport: { width: 384, height: 680 }, deviceScaleFactor: 3, offline: true });
  page.setDefaultTimeout(15000);
  const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; font-src data:; img-src data:; base-uri \'none\'">';
  await page.setContent(html.replace(/<head>/i, "<head>" + policy), { waitUntil: "domcontentloaded" });
  const cover = page.locator(`.edition-cover[data-edition="${edition}"]`);
  if (await cover.count() !== 1) throw new Error("No unique cover for this edition");
  if (isPeriod) {
    await page.addStyleTag({ content: fonts + `
      .toolbar,.sheet{display:none!important}
      .period-cover{--sans:EditionSans,sans-serif;--serif:EditionSerif,EditionSans,serif;margin:0}
    ` });
  } else await page.addStyleTag({ content: fonts + `
    :root{--sans:EditionSans,sans-serif;--serif:EditionSerif,EditionSans,serif}
    .toolbar,.report-only,.related{display:none!important}.telegram-only{display:inline}
    .edition-cover{display:flex;flex-direction:column;margin:0;padding:12px 14px 14px}
    .edition-cover header{order:1}.report-grid{display:block;order:2}.counts{order:3;grid-template-columns:repeat(3,minmax(0,1fr));margin:8px 0 0}
    .counts [data-kpi=risk],.counts [data-kpi=regulation],.counts [data-kpi=market]{display:none}
    .counts [data-kpi=analyzed]{border-left:0}.counts dt{font-size:13px}.counts dd{font-size:22px}
    .window{margin-bottom:9px}.stories{border-top:1px solid var(--ink)}.stories li:last-child{border:0}
    .news-row{display:grid;grid-template-columns:22px max-content minmax(0,1fr);align-items:baseline;column-gap:6px;row-gap:2px;padding:8px 0}
    .copy{display:contents}.serial{grid-area:1/1/2/2;display:block;align-self:baseline;text-align:left}
    .headline{grid-area:1/2/2/4;word-break:keep-all;overflow-wrap:anywhere;font:800 16px/1.4 var(--sans)}
    .labels{grid-area:2/2/3/3;flex-direction:row;gap:4px;font-size:12px}.category{order:-1}
    .tone{background:none!important;padding:0}.tone:before{content:"· ";color:var(--muted)}
    .byline{grid-area:2/3/3/4;font-size:12px;font-weight:500}.byline:before,.byline:after{content:none}
    .supporting{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--ink);padding:5px 0;color:var(--brand)}
    .supporting small{font-size:12px}.stories li:first-child{border-bottom:1px solid var(--ink)}
    [data-story="1"]{grid-template-columns:max-content minmax(0,1fr);gap:4px 7px;padding:11px 0}
    [data-story="1"] .serial{display:none}.lead-kicker{grid-area:1/1;font-size:13px;font-weight:bold;color:var(--brand)}
    [data-story="1"] .labels{grid-area:1/2;justify-self:start;border-left:1px solid var(--line);padding-left:7px}
    [data-story="1"] .headline{grid-area:2/1/3/-1;font:800 27px/1.28 var(--serif);padding:3px 0}
    [data-story="1"] .byline{grid-area:3/1/4/-1}
    ${options.includes("--published") ? "" : '.mast time::after{content:" · 테스트"}'}` });
  await cover.evaluate(async el => {
    await Promise.race([document.fonts.ready, new Promise((_, reject) =>
      setTimeout(() => reject(new Error("Font loading timed out")), 10000))]);
    const rows = [...el.querySelectorAll("[data-story]")].filter(row => row.getClientRects().length);
    const period = el.classList.contains("period-cover");
    if ([...document.fonts].some(f => f.status === "error") || el.scrollWidth > el.clientWidth ||
        rows.length !== Number(el.dataset.coverCount) || rows.length > (period ? 3 : 4) ||
        [...el.querySelectorAll(".serial")].some(s => s.offsetHeight > parseFloat(getComputedStyle(s).lineHeight) + 1) ||
        rows.some((row, i) => Number(row.dataset.story) !== i + 1 || !row.querySelector(period ? "strong" : ".headline")?.textContent.trim()) ||
        (!rows.length && !el.querySelector(".empty"))) throw new Error("Invalid report cover");
  });
  await cover.screenshot({ path: output, animations: "disabled" });
} finally {
  await browser.close();
}
