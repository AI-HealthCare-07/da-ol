import { useSyncExternalStore } from "react";

/** 데스크톱 기준 폭. Tailwind `lg`(1024px)와 같음 (REQ-NFR-008) */
export const DESKTOP_QUERY = "(min-width: 1024px)";

/** 화면 폭 조건이 맞는지. 창 크기가 바뀌어 조건이 달라지면 다시 그림 */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const mql = window.matchMedia(query);
      mql.addEventListener("change", onChange);
      return () => mql.removeEventListener("change", onChange);
    },
    () => window.matchMedia(query).matches,
  );
}
