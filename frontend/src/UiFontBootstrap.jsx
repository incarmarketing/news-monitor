import { useLayoutEffect } from "react";
import fontUrl from "pretendard/dist/web/variable/woff2/PretendardVariable.woff2?url";
import { prepareUiFont } from "./uiFont.js";

export default function UiFontBootstrap({ children }) {
  useLayoutEffect(() => {
    const root = document.documentElement;
    if (root.dataset.uiFont) return undefined;
    const controller = new AbortController();
    let frame;
    prepareUiFont({ url: fontUrl, signal: controller.signal }).then(choice => {
      if (controller.signal.aborted) return;
      root.style.setProperty("--ui-font-family", choice.family);
      // Let hidden charts measure the chosen typeface before the first visible paint.
      frame = requestAnimationFrame(() => {
        frame = requestAnimationFrame(() => { root.dataset.uiFont = choice.source; });
      });
    });
    return () => { controller.abort(); cancelAnimationFrame(frame); };
  }, []);
  return <>{children}<div className="font-bootstrap" aria-hidden="true">
    <div className="font-bootstrap-header"><i className="font-bootstrap-logo"/><div>{[0, 1, 2, 3, 4, 5].map(index => <i key={index}/>)}</div><i className="font-bootstrap-status"/></div>
    <div className="font-bootstrap-body"><i/>{[0, 1, 2, 3, 4].map(index => <span key={index}/>)}<i/></div>
  </div></>;
}
