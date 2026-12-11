import { useSyncExternalStore } from "react";

export const PHONE_VIEWPORT = "screen and (max-width: 760px)";
const snapshot = () => window.matchMedia(PHONE_VIEWPORT).matches;
function subscribe(listener) {
  const media = window.matchMedia(PHONE_VIEWPORT);
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}

export function usePhoneViewport() {
  return useSyncExternalStore(subscribe, snapshot, () => false);
}
