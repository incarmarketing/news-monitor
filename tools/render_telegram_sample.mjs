// Render only the historical test card. No bot credentials are needed here.
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const require = createRequire(new URL("frontend/package.json", root));
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const { createElement } = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const { Tag, Newspaper } = require("lucide-react");
const icon = component => renderToStaticMarkup(createElement(component, { size: 24, strokeWidth: 1.8 }));
const read = file => readFile(new URL(file, root));
const sample = JSON.parse(await read("data/daily/2026-11-30-08.json"));
const article = sample.articles.find(a => a.link === "https://www.fntimes.com/html/view.php?ud=2026112923185127708a55064dd1_18");
if (!article || !process.argv[2]) throw new Error("Missing archive article or output path.");

const header = await read("tests/fixtures/telegram-radar-sample.png");
const fonts = [];
for (const [weight, name] of [[600, "SemiBold"], [800, "ExtraBold"]]) {
  const font = await read("frontend/node_modules/pretendard/dist/web/static/woff/Pretendard-" + name + ".woff");
  fonts.push(`@font-face{font-family:Pretendard;font-weight:${weight};src:url(data:font/woff;base64,${font.toString("base64")})}`);
}

const browser = await chromium.launch({ headless: true, channel: process.env.PLAYWRIGHT_CHANNEL || "chrome" });
try {
  const page = await browser.newPage({ viewport: { width: 384, height: 600 }, deviceScaleFactor: 3, offline: true });
  await page.setContent(`<!doctype html><html lang="ko"><meta charset="UTF-8">
    <style>
      ${fonts.join("\n")}
      body{margin:0;background:#fff;color:#101113;font-family:Pretendard,sans-serif;letter-spacing:0}
      img{display:block;width:100%;height:auto}
      article{padding:14px 16px 17px}
      h1{font-size:24px;font-weight:800;line-height:1.34;margin:0;word-break:keep-all;overflow-wrap:anywhere}
      p{font-size:16px;font-weight:600;color:#414347;margin:9px 0 12px}
      footer{border-top:1px solid #bec3c9;display:flex;justify-content:space-between;padding-top:12px;
        font-weight:800;font-size:17px;color:#202123}
      span{display:flex;align-items:center;gap:7px}
    </style>
    <main>
      <img alt="" src="data:image/png;base64,${header.toString("base64")}">
      <article>
        <h1></h1><p></p>
        <footer><span>${icon(Tag)}정책·규제</span><span>${icon(Newspaper)}관련 보도 3건</span></footer>
      </article>
    </main></html>`);
  // The archived feed truncates the last syllable. Use the approved sample's subtitle and publisher time.
  await page.evaluate(async ({ title, source }) => {
    const headline = document.querySelector("h1");
    headline.innerText = title.split("…")[0] + "…\n정상영업 설계사 피해\n최소화 한목소리";
    document.querySelector("p").textContent = source + "   ·   2026.11.30 00:00";
    await document.fonts.ready;
    await document.querySelector("img").decode();
    if (document.fonts.size !== 2 || [...document.fonts].some(f => f.status !== "loaded")
        || document.body.scrollWidth > 384 || headline.clientHeight > 100) {
      throw new Error("Check Korean fonts and headline wrapping");
    }
  }, { title: article.title, source: article.source });
  await page.locator("main").screenshot({ path: process.argv[2] });
} finally {
  await browser.close();
}
