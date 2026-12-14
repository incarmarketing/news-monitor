import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { openDashboard } from "./qa-pages.mjs";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE_PATH || "playwright");
const url = new URL(process.env.DESIGN_QA_URL || "http://127.0.0.1:4196/");
url.searchParams.set("section", "media");
const out = path.resolve(process.env.DESIGN_QA_OUT || ".qa/mobile-media");
await mkdir(out, { recursive: true });
const today = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
const date = offset => new Date(Date.parse(today + "T00:00:00Z") + offset * 86400000).toISOString().slice(0,10);
const articles = [
  [0, "보험 지급 심사 기준 안내", "neutral"], [-1, "보험 소비자 보호 지원 확대", "positive"],
  [-4, "보험 판매수수료 감독 검사 강화", "caution"], [-19, "보험계약 고지 의무 위반", "negative"],
  [-89, "보험산업 월간 동향 발표", "neutral"],
].map(([offset,title,tone],i) => ({ article_hash: "trend-" + i, title, tone, category:"industry", source:"보험저널", link:"https://example.com/trend/" + i, report_date:date(offset), pub_date:date(offset) + "T01:00:00Z" }));
Object.assign(articles[0], { title: "인카금융서비스, 보험설계사 교육센터 신규 개소", category: "own", own_mentioned: true });
const browser = await chromium.launch({ executablePath:process.env.PLAYWRIGHT_EXECUTABLE_PATH });
try {
  for (const width of [320,360,390,1440]) {
    const page = await browser.newPage({ viewport:{ width,height:844 }, reducedMotion:"reduce" });
    const reads = [], errors = [];
    const checkRecovery = width === 390 || width === 1440;
    if (width === 1440) await page.clock.install({ time: new Date(today + "T09:00:00+09:00") });
    let disconnected = false;
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => new URL(route.request().url()).origin === url.origin && ["GET","HEAD"].includes(route.request().method()) ? route.continue() : route.abort());
    await page.route(/\/supabase\.json(?:\?.*)?$/, route => route.fulfill({json:{url:"https://trend.invalid",anon_key:"fixture"}}));
    await page.route("https://trend.invalid/**", route => {
      const req = route.request(), headers = {"access-control-allow-origin":"*","access-control-allow-headers":"*"};
      if (req.method() === "OPTIONS") return route.fulfill({status:204,headers});
      const {action,payload={}} = req.postDataJSON() || {};
      if (action === "article_range") {
        reads.push([payload.start_date,payload.end_date]);
        if (disconnected) return route.abort("connectionreset");
        if (checkRecovery && reads.length === 1) return route.fulfill({ headers, status: 503, body: "Unavailable" });
        return route.fulfill({headers,json:{ok:true, articles:articles.filter(r=>r.report_date>=payload.start_date && r.report_date<=payload.end_date),next_offset:null}});
      }
      if (action === "snapshot") return route.fulfill({headers,json:{ok:true,data:{articles}}});
      if (action === "changes") return route.fulfill({headers,json:{ok:true,data:{},revisions:{news_articles:"unchanged"}}});
      if (action === "workflow_health" || (action === "rest" && payload.method === "GET") || req.method() === "GET") return route.fulfill({headers,json:{ok:true,data:[]}});
      return route.abort();
    });
    await openDashboard(page, url.href);
    const main=page.locator(".media-page:visible:not(.workspace-loading)");
    const ready=main.locator('.media-intel-board[aria-busy="false"]');
    await ready.waitFor();
    const days=width>760?30:7;
    assert.equal(await main.getByRole("button",{name:days+"일",exact:true}).getAttribute("aria-pressed"),"true");
    assert.ok(reads.length && reads.every(([start,end])=>start===date(1-days) && end===today),"incorrect initial request: "+JSON.stringify(reads));
    if (checkRecovery) {
      const headline = main.locator(".media-issue-entry h3").filter({ hasText: articles[0].title });
      const count = main.locator(width === 390 ? ".mobile-tone-choices button:first-child b" : ".media-trend-heading > span");
      await headline.waitFor();
      assert.equal(parseInt(await count.innerText(), 10), days === 7 ? 3 : 4);
      const otherDays = days === 7 ? 30 : 7;
      await page.evaluate(() => { window.__mediaDocument = true; });
      disconnected = true;
      await main.getByRole("button", { name: otherDays + "일", exact: true }).click();
      await main.getByRole("button", { name: "다시 조회", exact: true }).waitFor();
      disconnected = false;
      if (width === 1440) await page.clock.fastForward(61000);
      else await page.evaluate(() => window.dispatchEvent(new Event("online")));
      await headline.waitFor();
      await ready.waitFor();
      assert.equal(parseInt(await count.innerText(), 10), otherDays === 7 ? 3 : 4);
      assert.equal(await page.evaluate(() => window.__mediaDocument), true, "recovery reloaded the document");
      await main.getByRole("button", { name: days + "일", exact: true }).click();
      await ready.waitFor();
      console.log(width+"px: initial 503 and lost connection recovered without refresh");
    }
    if (width>760) {
      assert.equal(await main.locator(".tone-panel").count(),4);
      assert.ok(await main.getByRole("button",{name:"다운로드"}).isVisible());
    } else {
      const chart=main.locator(".mobile-tone-bars");
      const folder=main.getByRole("region",{name:"일별 논조 흐름"});
      const pager=folder.getByRole("group",{name:"그래프 표시 구간"});
      const labels=chart.locator("li > small");
      const assertCompactAxis=async()=>{
        assert.doesNotMatch(await folder.innerText(),/\d{2}\/\d{2}\s*[~–-]\s*\d{2}\/\d{2}/,"duplicate date range below axis");
        assert.doesNotMatch(await folder.innerText(),/합계\s*·\s*건/);
        const bottomGap=await chart.evaluate(node=>node.closest("section").getBoundingClientRect().bottom-node.getBoundingClientRect().bottom);
        assert.ok(bottomGap>=0 && bottomGap<=8,"space left below axis: "+bottomGap);
      };
      await chart.waitFor();
      assert.equal(await main.locator(".tone-panel,.media-export").count(),0);
      assert.deepEqual(await labels.allTextContents(),Array.from({length:7},(_,i)=>date(i-6).slice(5).replace("-","/")));
      assert.equal(await pager.count(),0);
      await assertCompactAxis();
      assert.equal(await chart.getAttribute("aria-label"),"전체 날짜별 기사 수");
      await page.screenshot({path:path.join(out,width+"-media-bars.png"),animations:"disabled"});
      for (const name of ["전체","부정","주의","중립","긍정"]) {
        const tab=main.locator(".mobile-tone-choices").getByRole("button",{name:new RegExp("^"+name)});
        await tab.click();
        const numbers=await chart.locator("li b").allTextContents();
        assert.equal(numbers.reduce((sum,v)=>sum+Number(v.replaceAll(",","")),0),Number((await tab.locator("b").innerText()).replace(/[^\d]/g,"")));
      }
      assert.ok(await main.locator(".media-issues").evaluate(node=>node.getBoundingClientRect().top < node.parentNode.querySelector(".media-keywords").getBoundingClientRect().top));
      for(const count of [30,90]){
        await main.getByRole("button",{name:count+"일",exact:true}).click();
        const previous=main.getByRole("button",{name:"이전 7일"});
        await previous.waitFor();
        await ready.waitFor();
        assert.ok(await pager.evaluate(node=>node.getBoundingClientRect().bottom<=node.closest("section").querySelector("ol").getBoundingClientRect().top));
        await assertCompactAxis();
        const all=[];
        while(true){
          all.push(...await labels.allTextContents());
          if(await previous.isDisabled())break;
          await previous.click();
        }
        assert.equal(all.length,count);
        assert.equal(new Set(all).size,count);
        const next=pager.getByRole("button",{name:"다음 7일"});
        await next.click();
        assert.equal(await labels.count(),7);
        await assertCompactAxis();
      }
      await main.getByRole("button",{name:"기간 직접 선택"}).click();
      await main.getByLabel("시작 기준일").fill(date(-2));
      await main.getByRole("button",{name:"적용",exact:true}).click();
      await page.waitForFunction(()=>document.querySelectorAll(".mobile-tone-bars li").length===3);
      assert.equal(await pager.count(),0);
      await assertCompactAxis();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    assert.deepEqual(errors,[]);
    await page.close();
    console.log(width+"px: "+days+"-day default, range and chart OK");
  }
} finally { await browser.close(); }
