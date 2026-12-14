import type { DayState, GardenResponse } from "./garden";

// VITE_USE_MOCK=true일 때 쓰는 내 화단 가짜 데이터. 하루 1회 약 기준으로 날짜 칸과 순응도 숫자가 서로 맞습니다.
// 12/4~12/10: 꽃 6·빈 흙 1 → 7일 6/7, 12/1~12/10: 꽃 8·빈 흙 2 → 30일 8/10
// 화단 앨범(MED-020): 가입한 달은 2026-09로 두고, 지난달은 날짜마다 정해진 무늬로 꽃·빈 흙을 채웁니다.
const PAST: DayState[] = ["flower", "flower", "soil", "flower", "flower", "flower", "soil", "flower", "flower", "flower"];
const TODAY = "2026-12-11";
const THIS_MONTH = "2026-12";
const JOINED_MONTH = "2026-09";
const JOINED_DAY = 15; // 가입한 날 앞은 예정이 없어 빈 칸

function shift(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const index = y * 12 + (m - 1) + n;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

function pastState(month: string, day: number): DayState {
  if (month === JOINED_MONTH && day < JOINED_DAY) return "empty";
  return (day * 7 + Number(month.slice(5))) % 5 === 0 ? "soil" : "flower";
}

export function mockGetGarden(month: string = THIS_MONTH): Promise<GardenResponse> {
  // 범위 밖 달은 가장 가까운 달로 맞춤(실제 서버는 422)
  const view = month < JOINED_MONTH ? JOINED_MONTH : month > THIS_MONTH ? THIS_MONTH : month;
  const [y, m] = view.split("-").map(Number);
  const length = new Date(y, m, 0).getDate();
  const days = Array.from({ length }, (_, i) => ({
    date: `${view}-${String(i + 1).padStart(2, "0")}`,
    state: view === THIS_MONTH ? (PAST[i] ?? ("empty" as DayState)) : pastState(view, i + 1),
  }));
  return Promise.resolve({
    month: view,
    today: TODAY,
    prev_month: view > JOINED_MONTH ? shift(view, -1) : null,
    next_month: view < THIS_MONTH ? shift(view, 1) : null,
    days,
    adherence: {
      last_7_days: { percent: 86, taken_count: 6, scheduled_count: 7 },
      last_30_days: { percent: 80, taken_count: 8, scheduled_count: 10 },
    },
  });
}
