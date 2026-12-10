// Offline photo renderer. Only the separate send step has Telegram credentials.
import { createRequire } from "node:module";
import { readFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const read = path => readFile(new URL(path, root));
const [, , edition, output] = process.argv;
const live = process.argv[4] === "--published";
if (!/^\d{4}-\d{2}-\d{2}-(08|13|18)$/.test(edition) || !output) {
  throw new Error("Expected a daily archive ID and an output PNG path");
}
const report = JSON.parse(await read(`data/daily/${edition}.json`));
const { date, window: { slot }, metrics, articles } = report;
const counts = [metrics.analyzed ?? metrics.total_after_cluster ?? metrics.total,
  metrics.own_total, metrics.own_by_tone?.negative ?? metrics.own_negative];
if (`${date}-${slot}` !== edition || !counts.every(n => Number.isInteger(n) && n >= 0)
    || counts[2] > counts[1] || !articles.length) {
  throw new Error("Missing or inconsistent report data");
}

// A reviewed cover can shorten headlines, but must reference this edition's real articles.
const cover = !live && await read(`tests/fixtures/telegram-daily-${edition}.json`).catch(error => {
  if (error.code !== "ENOENT") throw error;
});
const stories = cover ? JSON.parse(cover).map(({ link, title }) => {
  const article = articles.find(a => a.link === link);
  if (!article?.source) throw new Error("Cover story not found in this edition");
  return { title, source: article.source };
}) : [];
if (!cover) {
  const categories = new Set();
  for (const article of articles) {
    if (!article.title || !article.source || categories.has(article._category)) continue;
    categories.add(article._category);
    const suffix = " - " + article.source;
    const title = article.title.endsWith(suffix) ? article.title.slice(0, -suffix.length) : article.title;
    stories.push({ title, source: article.source });
    if (stories.length === 3) break;
  }
}
if (!stories.length) throw new Error("No previewable articles in this edition");

const require = createRequire(import.meta.url);
const runtime = ".qa/telegram-fonts/node_modules";
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || "../" + runtime + "/playwright");
const font = async (family, weight, path) =>
  `@font-face{font-family:${family};font-weight:${weight};src:url(data:font/${path.split(".").pop()};base64,${(await read(path)).toString("base64")})}`;
const serif = `${runtime}/@fontsource/nanum-myeongjo/files/nanum-myeongjo`;
const sans = "frontend/node_modules/pretendard/dist/web/static/woff/Pretendard";
const fonts = [
  await font("Newspaper", 800, `${serif}-korean-800-normal.woff2`),
  await font("Digits", 800, `${serif}-latin-800-normal.woff2`),
  await font("Pretendard", 600, `${sans}-SemiBold.woff`),
  await font("Pretendard", 800, `${sans}-ExtraBold.woff`),
  await font("Pretendard", 900, `${sans}-Black.woff`),
];
const logo = (await read("assets/logo.png")).toString("base64");
const browser = await chromium.launch({ headless: true, channel: process.env.PLAYWRIGHT_CHANNEL || "chrome" });
try {
  const page = await browser.newPage({ viewport: { width: 384, height: 640 }, deviceScaleFactor: 3, offline: true });
  await page.setContent(`<!doctype html><html lang="ko"><meta charset="utf-8">
    <style>
      ${fonts.join("\n")}
      body{margin:0;background:white;color:#080807;font:800 16px/1.25 Pretendard,sans-serif;letter-spacing:0}
      main{padding:12px 11px 9px}
      header,section,p,footer,header b{display:flex;align-items:center;justify-content:space-between}
      header{border-bottom:7px double #080807;padding:0 2px 8px 4px;font-weight:600;color:#464646}
      header b{font-size:20px;font-weight:900;gap:7px;color:#050505}
      img{height:30px;filter:brightness(0)}
      section{font-size:30px;font-weight:900;padding:7px 0 6px;border-bottom:1px solid #5b5b5b}
      time{font:800 29px/1.1 Digits,serif;padding:0 5px;background:#f1ffa1}
      h1{font:800 42px/1.18 Digits,Newspaper,Pretendard,serif;white-space:pre-line;word-break:keep-all;
        overflow-wrap:anywhere;margin:11px 0 6px;-webkit-text-stroke:.012em}
      u{text-decoration:underline .19em #e5fa65;text-underline-offset:-.07em;text-decoration-skip-ink:none}
      aside,small{color:#494949;font-size:15px;font-weight:600}
      aside{margin-bottom:10px}
      p{gap:8px;margin:0;border-top:1px solid #646464;min-height:40px}
      p span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      small{flex:none;font-size:14px;max-width:32%;word-break:keep-all;overflow-wrap:anywhere;text-align:right}
      footer{margin:3px -5px 0;background:#f2fbb7;border-radius:5px;padding:11px 0;font-size:17px;font-weight:600}
      footer span{flex:auto;text-align:center;white-space:nowrap}
      footer span+span{border-left:1px solid #555637}
      strong{font-size:1.15em;font-weight:900}
    </style><main>
      <header><b><img alt="INCAR" src="data:image/png;base64,${logo}">RADAR</b>${date.replaceAll("-", ".")}${live ? "" : " &nbsp;|&nbsp; 테스트"}</header>
      <section>일일 언론 동향<time>${slot}:00</time></section>
      <h1></h1><aside></aside>
      <footer>${["분석", "당사 언급", "당사 부정"].map((label, i) =>
        `<span>${label} <strong>${counts[i]}건</strong></span>`).join("")}</footer>
    </main></html>`);
  await page.evaluate(async ([lead, ...others]) => {
    const title = document.querySelector("h1");
    const [last] = lead.title.match(/\S+$/) || [""];
    const mark = document.createElement("u");
    mark.textContent = last;
    title.append(lead.title.slice(0, lead.title.length - last.length), mark);
    document.querySelector("aside").textContent = lead.source;
    const footer = document.querySelector("footer");
    for (const story of others) {
      const row = document.createElement("p");
      for (const [tag, text] of [["span", story.title], ["small", story.source]]) {
        const el = document.createElement(tag);
        el.textContent = text;
        row.append(el);
      }
      footer.before(row);
    }
    await document.querySelector("img").decode();
    await document.fonts.ready;
    if ([...document.fonts].some(f => f.status === "error")) throw new Error("Font unavailable");
    for (let size = 42; size > 24 && title.offsetHeight > size * 2.36 + 1; size--) {
      title.style.fontSize = (size - 1) + "px";
    }
    for (const line of document.querySelectorAll("p span")) {
      for (let size = 16; size > 14 && line.scrollWidth > line.clientWidth; size -= .25) {
        line.style.fontSize = (size - .25) + "px";
      }
    }
    if (document.body.scrollWidth > 384 || title.offsetHeight > 148 || footer.scrollWidth > footer.clientWidth) {
      throw new Error("Daily preview layout overflow");
    }
  }, stories);
  await page.locator("main").screenshot({ path: output });
} finally {
  await browser.close();
}
