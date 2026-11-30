import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export default function OverflowHeadline({ headline, children, active = true }) {
  const root = useRef(null);
  const tooltip = useRef(null);
  const [position, setPosition] = useState(null);
  useLayoutEffect(() => { setPosition(null); }, [active, headline]);
  const show = () => {
    const node = root.current?.firstElementChild;
    if (!node || (node.scrollHeight <= node.clientHeight + 1 && root.current.scrollHeight <= root.current.clientHeight + 1)) return;
    const rect = root.current.getBoundingClientRect();
    const width = Math.min(720, innerWidth - 32);
    setPosition({ left: Math.max(16, Math.min(innerWidth - width - 16, rect.left)), top: rect.bottom + 8, width });
  };
  useLayoutEffect(() => {
    if (!position || !tooltip.current) return;
    const rect = tooltip.current.getBoundingClientRect();
    const top = Math.max(16, root.current.getBoundingClientRect().top - rect.height - 8);
    if (rect.bottom > innerHeight - 16 && Math.abs(position.top - top) > 1) setPosition(current => ({ ...current, top }));
  }, [position]);
  return <>
    <h3 ref={root} className="desk-headline" onMouseEnter={show} onMouseLeave={() => setPosition(null)} onFocus={show} onBlur={() => setPosition(null)} onKeyDown={event => { if (event.key === "Escape") setPosition(null); }}>{children}</h3>
    {position && createPortal(<div ref={tooltip} className="desk-headline-preview" role="tooltip" style={position}>{headline}</div>, document.body)}
  </>;
}
