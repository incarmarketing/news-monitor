import { useEffect, useState } from "react";
import { currentKstClock, digitalClockGlyphs } from "./headerStatusPresentation.js";

export default function NewsroomClock() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let timer;
    const update = () => {
      window.clearTimeout(timer);
      if (document.visibilityState === "hidden") return;
      const current = Date.now();
      setNow(current);
      timer = window.setTimeout(update, 60000 - current % 60000 + 20);
    };
    update();
    document.addEventListener("visibilitychange", update);
    window.addEventListener("focus", update);
    window.addEventListener("pageshow", update);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", update);
      window.removeEventListener("focus", update);
      window.removeEventListener("pageshow", update);
    };
  }, []);
  const clock = currentKstClock(now);
  return <time className="newsroom-digital-clock" dateTime={clock.dateTime} title={clock.title} aria-label={clock.title}>
    <span className="newsroom-clock-date" aria-hidden="true">{clock.dateLabel}</span>
    <span className="newsroom-clock-digits" aria-hidden="true"><span className="sr-only">{clock.timeLabel}</span>{digitalClockGlyphs(clock.timeLabel).map((glyph, index) => glyph.character === ":"
      ? <span className="newsroom-clock-colon" key={index}><i/><i/></span>
      : <span className="newsroom-clock-digit" data-digit={glyph.character} key={index}>{[..."abcdefg"].map(segment => <i key={segment} data-segment={segment} data-lit={glyph.segments.includes(segment)}/>)}</span>)}</span>
  </time>;
}
