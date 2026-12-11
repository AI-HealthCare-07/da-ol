import type { DayState, GardenResponse } from "./garden";

// VITE_USE_MOCK=true일 때 쓰는 내 화단 가짜 데이터. 30일은 '기록이 없어요' 화면도 보이게 null로 둡니다.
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
      last_7_days: { percent: 86, taken_count: 12, scheduled_count: 14 },
      last_30_days: { percent: null, taken_count: 0, scheduled_count: 0 },
    },
  });
}
