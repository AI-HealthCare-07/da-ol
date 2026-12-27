import { isClockTime } from "./clockTime";
import { isValidDate } from "./date";

// 복약 알림은 회차를 찾는 두 값만 로그인 전후로 전달합니다.
export function loginReturn(path?: string) {
  if (!path) return;
  if (path === "/partner" || /^\/partner\/invite\/[^/?#]+$/.test(path)) return path;
  if (!path.startsWith("/?")) return;
  const params = new URLSearchParams(path.slice(2));
  const date = params.get("date");
  const time = params.get("time");
  if (date && time && isValidDate(date) && isClockTime(time)) return `/?date=${date}&time=${time}`;
}
