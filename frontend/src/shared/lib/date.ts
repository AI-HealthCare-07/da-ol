// 날짜는 모두 한국 시간 기준 (명세 1장)

/** 한국 시간 오늘 날짜 "YYYY-MM-DD" */
export function todayKST(): string {
  return new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
}

/** 하루가 바뀌는 기본 시각(기본 일과 03:00, 명세 4-10) */
const DAY_BOUNDARY_HOURS = 3;

/** 서버 routine_today()와 같은 '오늘' "YYYY-MM-DD". 00:00~03:00에는 어제입니다.
 *  처방 시작일 기본값·끝난 기간 검사처럼 서버가 '오늘'로 판단하는 곳에 씁니다.
 *  화면에는 회원이 저장한 일과가 없어 기본 경계(03:00)를 씁니다. 저장한 일과가 다르면 서버 검사가 최종 기준입니다. */
export function routineTodayKST(now: Date = new Date()): string {
  return new Date(now.getTime() - DAY_BOUNDARY_HOURS * 3_600_000).toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
}

/** "YYYY-MM-DD"가 실제로 있는 날짜인지 */
export function isValidDate(s: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const [y, m, d] = s.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

/** 만 나이 (한국 시간 오늘 기준) */
export function ageOn(birth: string, today = todayKST()): number {
  const [by, bm, bd] = birth.split("-").map(Number);
  const [ty, tm, td] = today.split("-").map(Number);
  return ty - by - (tm < bm || (tm === bm && td < bd) ? 1 : 0);
}

/** "2026-11-20" -> "11월 20일" */
export function monthDay(ymd: string): string {
  const [, m, d] = ymd.split("-").map(Number);
  return `${m}월 ${d}일`;
}

/** "1958-03-14" -> "1958. 03. 14" (A-1-2 확인 팝업, E-1 내 정보) */
export function dotDate(ymd: string): string {
  return ymd.replaceAll("-", ". ");
}
