export default function stableWebfontDisplay() {
  return {
    postcssPlugin: "stable-webfont-display",
    AtRule: {
      "font-face": rule => {
        const family = rule.nodes.find(node => node.type === "decl" && node.prop === "font-family")?.value.replace(/^(['"])(.*)\1$/, "$2");
        if (family !== "Pretendard Variable") return;
        let found = false;
        rule.walkDecls("font-display", declaration => { declaration.value = "optional"; found = true; });
        if (!found) rule.append({ prop: "font-display", value: "optional" });
      },
    },
  };
}
