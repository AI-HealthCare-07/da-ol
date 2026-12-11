import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { mockGetGarden } from "./mock";

// 내 화단 응답 (명세 7-A GET /gardens/me, REQ-MED-006). 연속 기록(재경)·포인트(설아) 칸은 각 담당이 더합니다.
export type DayState = "flower" | "soil" | "empty"; // 꽃 / 빈 흙(다 못 먹은 지난날) / 빈 칸(예정 없음·오늘·미래)

export interface GardenDay {
  date: string; // YYYY-MM-DD
  state: DayState;
}

export interface AdherenceWindow {
  percent: number | null; // 예정이 0건이면 null → "기록이 없어요"
  taken_count: number;
  scheduled_count: number;
}

export interface Adherence {
  last_7_days: AdherenceWindow; // 어제까지 7일
  last_30_days: AdherenceWindow; // 어제까지 30일
}

export interface GardenResponse {
  month: string; // "2026-12"
  today: string;
  days: GardenDay[]; // 이번 달 1일 ~ 말일
  adherence: Adherence;
}

export function getGarden(): Promise<GardenResponse> {
  if (USE_MOCK) return mockGetGarden();
  return api<GardenResponse>("/gardens/me");
}
