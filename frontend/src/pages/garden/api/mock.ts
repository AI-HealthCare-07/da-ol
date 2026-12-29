import { ApiError } from "@/shared/api/client";
import { TODAY, THIS_MONTH, TAKEN, JOINED_MONTH, stateOf, flowerCodeOf } from "@/shared/api/mockFlowerHistory";
import { mockGetPoints } from "@/shared/api/mock";
import type { AdherenceWindow, GardenResponse } from "./garden";

// VITE_USE_MOCK=true일 때 쓰는 내 화단 가짜 데이터. 날짜 칸을 누르면 홈 목업으로 가므로 오늘(11/20)과 11/14~11/19 기록을
// 홈 목업(shared/api/mock.ts)과 같게 둡니다: 11/14·11/15 예정 없음, 11/16·11/18 다 못 먹음, 11/17·11/19 꽃.
// 화단 앨범(MED-020): 가입한 달은 2026-09로 두고, 그 밖의 날은 날짜마다 정해진 무늬로 꽃·빈 흙을 채웁니다.
function shift(month: string, n: number): string {
  const [y, m] = month.split("-").map(Number);
  const index = y * 12 + (m - 1) + n;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

function adherence(days: number): AdherenceWindow {
  const [y, m, d] = TODAY.split("-").map(Number);
  const states = Array.from({ length: days }, (_, i) => stateOf(new Date(Date.UTC(y, m - 1, d - 1 - i)).toISOString().slice(0, 10)));
  const taken = states.reduce((sum, s) => sum + TAKEN[s], 0);
  const scheduled = states.filter((s) => s !== "empty").length * 8;
  return { percent: Math.round((taken / scheduled) * 100), taken_count: taken, scheduled_count: scheduled };
}

export async function mockGetGarden(month: string = THIS_MONTH): Promise<GardenResponse> {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month) || month < JOINED_MONTH || month > THIS_MONTH) {
    throw new ApiError(422, { code: "INVALID_MONTH", message: "조회할 수 없는 달이에요." });
  }
  const view = month;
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
