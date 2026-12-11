import { navItems } from "../src/data.js";

export const sections = navItems.map(({ id, label }) => ({ id, name: id, label }));

export function expectedSection(id, width) {
  return id === "reports" && width > 760 && width <= 1240 ? "overview" : id;
}

export async function navigateSection(page, id) {
  const entry = page.locator(`.newsroom-navigation > button[data-section="${id}"]`);
  if (await entry.isVisible()) return entry.click();
  if (id === "management") {
    const url = new URL(page.url());
    url.searchParams.set("section", id);
    return page.goto(url.href, { waitUntil: "domcontentloaded" });
  }
  await page.getByRole("button", { name: "더보기", exact: true }).click();
  await page.getByRole("dialog", { name: "더보기" }).locator(`button[data-mobile-section="${id}"]`).click();
}

export function validateSectionState({ requested, width, actual, visibleText, errors = [] }) {
  const expected = expectedSection(requested, width);
  const failures = [];
  if (actual !== expected) failures.push(`Expected ${expected}, received ${actual || "no app shell"}`);
  if (!visibleText || visibleText.trim().length < 20) failures.push("Active workspace is empty");
  if (/화면 불러오는 중|화면을 표시하지 못|문제가 발생했습니다/.test(visibleText || "")) failures.push("Workspace did not finish rendering");
  failures.push(...errors);
  return failures;
}
