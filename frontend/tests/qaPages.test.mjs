import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { openDashboard } from "../scripts/qa-pages.mjs";

const target = "https://example.org/news/dashboard.html?section=overview";
const document = '<html><body><div id="root"></div><script type="module" src="main.js"></script></body></html>';

function fakePage(...loads) {
  const page = new EventEmitter();
  page.urls = [];
  page.goto = async url => {
    page.urls.push(url);
    const load = loads.shift();
    if (load instanceof Error) throw load;
    if (load.asset) {
      page.emit("response", {
        request: () => ({ resourceType: () => "script", url: () => load.asset }),
        status: () => 503, url: () => load.asset,
      });
    }
    return { ok: () => !load.status, status: () => load.status || 200, text: async () => load.html ?? document };
  };
  return page;
}

test("retry invalid Pages responses with a fresh URL and preserve the requested section", async () => {
  for (const failure of [
    { status: 503 }, { html: "" }, { html: "\0".repeat(200) }, { html: "<html><body>" },
    { html: "<html><body>Not deployed</body></html>" },
    { asset: "https://example.org/news/assets/main.js" }, new Error("net::ERR_CONNECTION_RESET"),
  ]) {
    const page = fakePage(failure, {});
    await openDashboard(page, target, { retryDelays: [0] });
    assert.equal(page.urls.length, 2);
    assert.notEqual(page.urls[0], page.urls[1]);
    assert.equal(new URL(page.urls[1]).searchParams.get("section"), "overview");
    assert.deepEqual(page.eventNames(), []);
  }
});

test("a persistent outage fails after bounded attempts and preserves the cause", async () => {
  const page = fakePage({ status: 503 }, { html: "" }, { html: "<html><body>" });
  await assert.rejects(openDashboard(page, target, { retryDelays: [0, 0] }), /incomplete HTML/);
  assert.equal(page.urls.length, 3);
  assert.deepEqual(page.eventNames(), []);
});

test("do not replay a healthy screen, unrelated asset, permission failure, or application error", async () => {
  const page = fakePage({}, { asset: "https://elsewhere.test/file.js" }, { status: 403 }, new Error("app failure"));
  await openDashboard(page, target);
  await openDashboard(page, target);
  await assert.rejects(openDashboard(page, target), /403/);
  await assert.rejects(openDashboard(page, target), /app failure/);
  assert.equal(page.urls.length, 4);
});
