import assert from "node:assert/strict";
import test from "node:test";
import postcss from "postcss";
import stableWebfontDisplay from "../build/stableWebfontDisplay.mjs";

test("UI font subsets cannot swap metrics after text is already visible", async () => {
  const css = '@font-face { font-family: "Pretendard Variable"; font-display: swap; font-weight: 45 920; src: url(subset.woff2); unicode-range: U+AC00-ACFF; }';
  const result = await postcss([stableWebfontDisplay()]).process(css, { from: undefined });
  assert.match(result.css, /font-display: optional/);
  assert.match(result.css, /font-weight: 45 920/);
  assert.match(result.css, /src: url\(subset.woff2\)/);
  assert.match(result.css, /unicode-range: U\+AC00-ACFF/);
});

test("unquoted UI fonts get the same stable policy without changing report fonts", async () => {
  const css = '@font-face { font-family: Pretendard Variable; src: url(ui.woff2); } @font-face { font-family: IncarReportCJK; font-display: block; src: url(report.woff2); }';
  const result = await postcss([stableWebfontDisplay()]).process(css, { from: undefined });
  assert.equal((result.css.match(/font-display: optional/g) || []).length, 1);
  assert.match(result.css, /font-family: IncarReportCJK; font-display: block/);
});
