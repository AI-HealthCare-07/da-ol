import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { mockGetGarden } from "./mock";

// 내 화단 응답 (명세 7-A GET /gardens/me, REQ-MED-006 · 화단 앨범 REQ-MED-020). 연속 기록(재경)·포인트(설아) 칸은 각 담당이 더합니다.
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
  month: string; // 보고 있는 달 "2026-12"
  today: string; // 보는 달과 상관없이 오늘
  prev_month: string | null; // 넘겨 볼 앞 달. 가입한 달이면 null
  next_month: string | null; // 넘겨 볼 뒤 달. 이번 달이면 null
  days: GardenDay[]; // 보는 달 1일 ~ 말일
  adherence: Adherence; // 보는 달과 상관없이 어제까지 7일·30일
}

// month("YYYY-MM")를 생략하면 이번 달. 가입한 달 ~ 이번 달 밖이면 서버가 VALIDATION_ERROR(422)
export function getGarden(month?: string): Promise<GardenResponse> {
  if (USE_MOCK) return mockGetGarden(month);
  const query = month ? `?month=${encodeURIComponent(month)}` : "";
  return api<GardenResponse>(`/gardens/me${query}`);
}

// 지난달 화단을 보고 있는지 (화단 앨범은 읽기 전용이라 바꾸는 버튼을 숨길 때 씀)
export function isPastMonth(garden: GardenResponse): boolean {
  return garden.month !== garden.today.slice(0, 7);
}
