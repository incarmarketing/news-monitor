import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { prepareUiFont, SYSTEM_FONT_FAMILY, UI_FONT_FAMILY, UI_FONT_TIMEOUT_MS } from "../src/uiFont.js";

function fixture() {
  let resolve, reject, timeout;
  const pending = new Promise((yes, no) => { resolve = yes; reject = no; });
  const added = [], cancelled = [], created = [];
  class Face {
    constructor(...args) { created.push(args); }
    load() { return pending; }
  }
  const options = { url: "/assets/ui.woff2", FontFaceClass: Face, fonts: { add: face => added.push(face) }, schedule: (fn, delay) => { timeout = { fn, delay }; return 1; }, cancel: id => cancelled.push(id) };
  return { options, resolve, reject, added, cancelled, created, timeout: () => timeout };
}

test("one complete variable font is registered before the UI font choice resolves", async () => {
  const f = fixture(), ready = prepareUiFont(f.options), face = {};
  f.resolve(face);
  assert.deepEqual(await ready, { source: "web", family: UI_FONT_FAMILY });
  assert.deepEqual(f.added, [face]);
  assert.deepEqual(f.created, [["Newsroom UI", 'url("/assets/ui.woff2")', { style: "normal", weight: "45 920" }]]);
  assert.deepEqual(f.cancelled, [1]);
});

test("a late download cannot replace the chosen system font or enter the font set", async () => {
  const f = fixture(), ready = prepareUiFont(f.options);
  assert.equal(f.timeout().delay, UI_FONT_TIMEOUT_MS);
  assert.ok(UI_FONT_TIMEOUT_MS <= 800);
  f.timeout().fn();
  const chosen = await ready;
  assert.deepEqual(chosen, { source: "system", family: SYSTEM_FONT_FAMILY });
  f.resolve({}); await Promise.resolve();
  assert.deepEqual(f.added, []);
  assert.equal(await ready, chosen);
});

test("a rejected download selects a readable fallback without retrying or registering a font", async () => {
  const f = fixture(), ready = prepareUiFont(f.options);
  f.reject(new Error("network unavailable"));
  assert.equal((await ready).source, "system");
  assert.deepEqual(f.added, []);
  assert.equal(f.created.length, 1);
});

test("an aborted bootstrap cannot register a font after unmount", async () => {
  const f = fixture(), controller = new AbortController();
  const ready = prepareUiFont({ ...f.options, signal: controller.signal });
  controller.abort();
  assert.equal((await ready).source, "system");
  f.resolve({}); await Promise.resolve();
  assert.deepEqual(f.added, []);
});

test("unsupported or already cancelled font loading falls back without issuing a request", async () => {
  const f = fixture(), controller = new AbortController(); controller.abort();
  assert.equal((await prepareUiFont({ ...f.options, FontFaceClass: null })).source, "system");
  assert.equal((await prepareUiFont({ ...f.options, signal: controller.signal })).source, "system");
  assert.equal((await prepareUiFont({ ...f.options, url: "" })).source, "system");
  assert.equal(f.created.length, 0);
});

test("constructor and registration errors do not leave the app waiting for fonts", async () => {
  const f = fixture();
  assert.equal((await prepareUiFont({ ...f.options, FontFaceClass: class { constructor() { throw new Error("unsupported"); } } })).source, "system");
  const ready = prepareUiFont({ ...f.options, fonts: { add() { throw new Error("font set unavailable"); } } });
  f.resolve({});
  assert.equal((await ready).source, "system");
});

test("all routes share one pre-paint font lock instead of automatic per-glyph subset downloads", () => {
  const main = fs.readFileSync(new URL("../src/main.jsx", import.meta.url), "utf8");
  const bootstrap = fs.readFileSync(new URL("../src/UiFontBootstrap.jsx", import.meta.url), "utf8");
  const css = fs.readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
  const html = fs.readFileSync(new URL("../index.html", import.meta.url), "utf8");
  assert.match(main, /appRoot.render\(<UiFontBootstrap><App \/><\/UiFontBootstrap>\)/);
  assert.doesNotMatch(main, /pretendardvariable-dynamic-subset/);
  assert.match(bootstrap, /if \(root.dataset.uiFont\) return undefined/);
  assert.match(bootstrap, /prepareUiFont\(\{ url: fontUrl/);
  assert.match(bootstrap, /root.style.setProperty\("--ui-font-family", choice.family\)/);
  assert.match(css, /html:not\(\[data-ui-font\]\) \.app-shell \{ visibility: hidden/);
  assert.match(css, /font: 18px\/1.55 var\(--ui-font-family\)/);
  assert.match(html, /rel="preload"[^>]*PretendardVariable\.woff2[^>]*as="font"[^>]*crossorigin/);
});
