import assert from "node:assert/strict";

export async function assertTextOnlySelects(root, label) {
  const controls = await root.locator(".app-select:visible").evaluateAll(nodes => nodes.map(node => {
    const style = getComputedStyle(node), box = node.getBoundingClientRect();
    const value = node.querySelector(".app-select-value"), text = value?.querySelector("span") || value;
    let centerOffset = null;
    if (text && value.scrollWidth <= value.clientWidth + 1) {
      const range = document.createRange(); range.selectNodeContents(text);
      const bounds = range.getBoundingClientRect();
      if (bounds.width) centerOffset = Math.abs(bounds.x + bounds.width / 2 - box.x - box.width / 2);
    }
    return { name: node.getAttribute("aria-label") || node.textContent, icons: node.querySelectorAll("svg").length, height: box.height, left: style.paddingLeft, right: style.paddingRight, align: style.textAlign, centerOffset };
  }));
  for (const control of controls) {
    const description = `${label}/${control.name}`;
    assert.equal(control.icons, 0, `${description}: trigger still has an icon`);
    assert.equal(control.height, 40, `${description}: control height changed`);
    assert.equal(control.left, "14px", `${description}: incorrect left inset`);
    assert.equal(control.right, control.left, `${description}: unequal label insets`);
    assert.equal(control.align, "center", `${description}: label is not centered`);
    if (control.centerOffset !== null) assert.ok(control.centerOffset <= 1, `${description}: label is ${control.centerOffset}px off center`);
  }
  return controls.length;
}

export async function chooseOption(page, control, value) {
  await control.click();
  await page.locator(`.app-select-content:visible .app-select-item[data-value=${JSON.stringify(String(value))}]`).click();
  assert.equal(await control.getAttribute("data-value"), String(value));
}
