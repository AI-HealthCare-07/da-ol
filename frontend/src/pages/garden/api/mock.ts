import { mockGetPoints } from "@/shared/api/mock";
import type { AdherenceWindow, DayState, GardenResponse } from "./garden";

// VITE_USE_MOCK=true일 때 쓰는 내 화단 가짜 데이터. 날짜 칸을 누르면 홈 목업으로 가므로 오늘(11/20)과 11/14~11/19 기록을
// 홈 목업(shared/api/mock.ts)과 같게 둡니다: 11/14·11/15 예정 없음, 11/16·11/18 다 못 먹음, 11/17·11/19 꽃.
// 화단 앨범(MED-020): 가입한 달은 2026-09로 두고, 그 밖의 날은 날짜마다 정해진 무늬로 꽃·빈 흙을 채웁니다.
const TODAY = "2026-11-20";
const THIS_MONTH = TODAY.slice(0, 7);
const SAME_AS_HOME: Record<string, DayState> = {
  "2026-11-14": "empty",
  "2026-11-15": "empty",
  "2026-11-16": "soil",
  "2026-11-17": "flower",
  "2026-11-18": "soil",
  "2026-11-19": "flower",
};
const TAKEN: Record<DayState, number> = { flower: 8, soil: 6, empty: 0 }; // 하루 8번 중 먹은 횟수
const JOINED_MONTH = "2026-09";
const JOINED_DAY = 15; // 가입한 날 앞은 예정이 없어 빈 칸

function shift(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const index = y * 12 + (m - 1) + n;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

function stateOf(date: string): DayState {
  if (date >= TODAY) return "empty";
  const [, month, day] = date.split("-").map(Number);
  if (date.startsWith(JOINED_MONTH) && day < JOINED_DAY) return "empty";
  return SAME_AS_HOME[date] ?? ((day * 7 + month) % 5 === 0 ? "soil" : "flower");
}

function adherence(days: number): AdherenceWindow {
  const [y, m, d] = TODAY.split("-").map(Number);
  const states = Array.from({ length: days }, (_, i) => stateOf(new Date(Date.UTC(y, m - 1, d - 1 - i)).toISOString().slice(0, 10)));
  const taken = states.reduce((sum, s) => sum + TAKEN[s], 0);
  const scheduled = states.filter((s) => s !== "empty").length * 8;
  return { percent: Math.round((taken / scheduled) * 100), taken_count: taken, scheduled_count: scheduled };
}

// 꽃 종류: 11월 1~10일은 튤립, 그 밖은 기본 꽃(데이지). 상점에서 고른 꽃이 화단에 어떻게 보이는지 확인용 (MED-023)
function flowerCodeOf(date: string): string | null {
  return date >= "2026-11-01" && date <= "2026-11-10" ? "tulip" : null;
}

export async function mockGetGarden(month: string = THIS_MONTH): Promise<GardenResponse> {
  // 범위 밖 달은 가장 가까운 달로 맞춤(실제 서버는 422)
  const view = month < JOINED_MONTH ? JOINED_MONTH : month > THIS_MONTH ? THIS_MONTH : month;
  const [y, m] = view.split("-").map(Number);
  const days = Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => {
    const date = `${view}-${String(i + 1).padStart(2, "0")}`;
    const state = stateOf(date);
    return { date, state, flower_code: state === "flower" ? flowerCodeOf(date) : null };
  });
  return {
    month: view,
    today: TODAY,
    prev_month: view > JOINED_MONTH ? shift(view, -1) : null,
    next_month: view < THIS_MONTH ? shift(view, 1) : null,
    streak: 1, // 11/18을 다 못 먹어서 11/19부터 1일
    days,
    adherence: { last_7_days: adherence(7), last_30_days: adherence(30) },
    point_balance: (await mockGetPoints()).point_balance,
  };
}
