export const SYSTEM_FONT_FAMILY = '"Malgun Gothic", "Apple SD Gothic Neo", Arial, sans-serif';
export const UI_FONT_FAMILY = `"Newsroom UI", ${SYSTEM_FONT_FAMILY}`;
export const UI_FONT_TIMEOUT_MS = 800;

export function prepareUiFont({ url, fonts = globalThis.document?.fonts, FontFaceClass = globalThis.FontFace, signal, timeoutMs = UI_FONT_TIMEOUT_MS, schedule = setTimeout, cancel = clearTimeout } = {}) {
  const fallback = { source: "system", family: SYSTEM_FONT_FAMILY };
  if (!url || !fonts?.add || !FontFaceClass || signal?.aborted) return Promise.resolve(fallback);
  return new Promise(resolve => {
    let settled = false, timer;
    const finish = value => {
      if (settled) return;
      settled = true;
      if (timer !== undefined) cancel(timer);
      signal?.removeEventListener("abort", abort);
      resolve(value);
    };
    const abort = () => finish(fallback);
    signal?.addEventListener("abort", abort, { once: true });
    timer = schedule(abort, timeoutMs);
    try {
      const face = new FontFaceClass("Newsroom UI", `url("${url}")`, { style: "normal", weight: "45 920" });
      face.load().then(loaded => {
        if (settled || signal?.aborted) return;
        try { fonts.add(loaded); finish({ source: "web", family: UI_FONT_FAMILY }); }
        catch { finish(fallback); }
      }, abort);
    } catch { abort(); }
  });
}
