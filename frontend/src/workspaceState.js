import { useLayoutEffect, useState } from "react";

const values = new Map();
const scrollPositions = new Map();

// Retain only small UI preferences, not mounted workspaces or article datasets.
export function useWorkspaceState(key, initialValue) {
  const state = useState(() => values.has(key) ? values.get(key) : typeof initialValue === "function" ? initialValue() : initialValue);
  useLayoutEffect(() => { values.set(key, state[0]); }, [key, state[0]]);
  return state;
}

export function useWorkspaceScroll(key, root) {
  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return undefined;
    const nodes = [...element.querySelectorAll("[data-workspace-scroll]")];
    const stored = scrollPositions.get(key) || {};
    for (const node of nodes) {
      const position = stored[node.dataset.workspaceScroll];
      if (position) { node.scrollTop = position.top; node.scrollLeft = position.left; }
    }
    return () => {
      scrollPositions.set(key, Object.fromEntries([...element.querySelectorAll("[data-workspace-scroll]")].map(node => [node.dataset.workspaceScroll, { top: node.scrollTop, left: node.scrollLeft }])));
    };
  }, [key, root]);
}
