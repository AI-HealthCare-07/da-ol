import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { mockGetStats } from "./mock";

// 복약 통계 응답 (명세 7-D GET /stats/me, REQ-MED-021).
// AdherenceWindow·DayState는 내 화단(pages/garden)과 같은 모양이지만, 같은 층 슬라이스끼리 가져오지 않는 규칙(FSD) 때문에 따로 둡니다.
export type StatPeriod = "week" | "month" | "year";
export type TimeSlot = "morning" | "lunch" | "dinner" | "bedtime";
export type Weekday = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
export type DayState = "flower" | "soil" | "empty"; // 꽃 / 빈 흙(다 못 먹은 지난날) / 빈 칸(예정 없음·오늘·미래)

export interface AdherenceWindow {
  percent: number | null; // 예정이 0건이면 null → "기록이 없어요"
  taken_count: number;
  scheduled_count: number;
}

export interface StatDay {
  date: string; // YYYY-MM-DD
  weekday: Weekday;
  adherence: AdherenceWindow;
}

export interface TimeSlotStat {
  slot: TimeSlot;
  adherence: AdherenceWindow;
}

export interface WeekStats {
  start: string; // 어제까지 7일의 첫날
  end: string; // 어제
  adherence: AdherenceWindow;
  days: StatDay[]; // 7개, 날짜 오름차순
  time_slots: TimeSlotStat[]; // 항상 4개, 아침 → 점심 → 저녁 → 취침 전
  most_missed_slot: TimeSlot | null;
}

export interface MonthStats {
  representative_flower_code: string;
  month: string; // "2026-12"
  adherence: AdherenceWindow; // 1일 ~ 어제
  flower_count: number;
  longest_flower_run: number; // 그달 안 최장 연속
}

export interface YearStats {
  representative_flower_code: string;
  year: number;
  days: { date: string; state: DayState }[]; // 1/1 ~ 12/31
  months: { month: string; adherence: AdherenceWindow }[]; // 12개
}

export interface StatsResponse {
  period: StatPeriod;
  today: string;
  week: WeekStats | null;
  month: MonthStats | null;
  year: YearStats | null;
}

export function getStats(period: StatPeriod): Promise<StatsResponse> {
  if (USE_MOCK) return mockGetStats(period);
  return api<StatsResponse>(`/stats/me?period=${period}`);
}
