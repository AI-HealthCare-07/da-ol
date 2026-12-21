// 날짜는 모두 한국 시간 기준 (명세 1장)

/** 한국 시간 오늘 날짜 "YYYY-MM-DD" */
export function todayKST(): string {
  return new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
}

/** 날짜 경계를 정하는 데 쓰는 일과 시각("HH:MM"). GET /users/me/daily-routines의 routines와 같은 모양 */
export interface BoundaryRoutines {
  weekday: { wake_time: string; sleep_time: string };
  weekend: { wake_time: string; sleep_time: string } | null;
}

/** 기본 일과(기상 07:00, 취침 23:00 → 경계 03:00, 명세 4-10) */
const DEFAULT_ROUTINES: BoundaryRoutines = { weekday: { wake_time: "07:00", sleep_time: "23:00" }, weekend: null };

const DAY_MINUTES = 24 * 60;
const KST_OFFSET_MS = 9 * 3_600_000;

const minutesOf = (hhmm: string) => {
  const [h, m] = hhmm.split(":").map(Number);
  return h * 60 + m;
};

/** "YYYY-MM-DD"의 KST 0시(밀리초) */
const kstMidnight = (ymd: string) => {
  const [y, m, d] = ymd.split("-").map(Number);
  return Date.UTC(y, m - 1, d) - KST_OFFSET_MS;
};

/** "YYYY-MM-DD"에 days일을 더한 날짜 */
const shiftDay = (ymd: string, days: number) => new Date(kstMidnight(ymd) + KST_OFFSET_MS + days * 86_400_000).toISOString().slice(0, 10);

const isWeekend = (ymd: string) => [0, 6].includes(new Date(kstMidnight(ymd) + KST_OFFSET_MS).getUTCDay());

const routineFor = (routines: BoundaryRoutines, ymd: string) =>
  isWeekend(ymd) && routines.weekend ? routines.weekend : routines.weekday;

/** `previous` 다음 날이 시작되는 시각을 `previous` 0시부터 잰 분. 서버 _day_start()와 같은 계산(명세 4-10):
 *  `previous` 일과의 취침과 다음 날 일과의 기상 사이 가운데. 취침이 다음 기상보다 늦으면 취침 시각(앞 날 취침 회차가 시각 전에 놓침이 되지 않게). */
function nextDayStartMinutes(routines: BoundaryRoutines, previous: string): number {
  const before = routineFor(routines, previous);
  let bedtime = minutesOf(before.sleep_time);
  if (bedtime < minutesOf(before.wake_time)) bedtime += DAY_MINUTES;
  const wake = minutesOf(routineFor(routines, shiftDay(previous, 1)).wake_time) + DAY_MINUTES;
  return bedtime >= wake ? bedtime : Math.floor((bedtime + wake) / 2);
}

/** 서버 routine_today()와 같은 '오늘' "YYYY-MM-DD"(app/services/daily_routine.py routine_day()를 옮김).
 *  오늘이 시작되는 시각(어제 취침과 오늘 기상 사이 가운데) 전이면 어제입니다. 기본 일과면 00:00~03:00이 어제.
 *  처방 시작일 기본값·끝난 기간 검사·남은 기간 문구처럼 서버가 '오늘'로 판단하는 곳에 씁니다.
 *  회원 일과를 받기 전(routines = null)에는 기본 일과로 계산합니다. 서버 검사가 최종 기준입니다. */
export function routineTodayKST(routines: BoundaryRoutines | null = null, now: Date = new Date()): string {
  const r = routines ?? DEFAULT_ROUTINES;
  const dayStart = (ymd: string) => {
    const previous = shiftDay(ymd, -1);
    return kstMidnight(previous) + nextDayStartMinutes(r, previous) * 60_000;
  };
  let day = shiftDay(now.toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" }), 1);
  while (dayStart(day) > now.getTime()) day = shiftDay(day, -1);
  return day;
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
