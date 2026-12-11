import type { DayState, GardenResponse } from "./garden";

// VITE_USE_MOCK=true일 때 쓰는 내 화단 가짜 데이터. 하루 1회 약 기준으로 날짜 칸과 순응도 숫자가 서로 맞습니다.
// 12/4~12/10: 꽃 6·빈 흙 1 → 7일 6/7, 12/1~12/10: 꽃 8·빈 흙 2 → 30일 8/10
const PAST: DayState[] = ["flower", "flower", "soil", "flower", "flower", "flower", "soil", "flower", "flower", "flower"];

export function mockGetGarden(): Promise<GardenResponse> {
  const days = Array.from({ length: 31 }, (_, i) => ({
    date: `2026-12-${String(i + 1).padStart(2, "0")}`,
    state: PAST[i] ?? ("empty" as DayState),
  }));
  return Promise.resolve({
    month: "2026-12",
    today: "2026-12-11",
    days,
    adherence: {
      last_7_days: { percent: 86, taken_count: 6, scheduled_count: 7 },
      last_30_days: { percent: 80, taken_count: 8, scheduled_count: 10 },
    },
  });
}
