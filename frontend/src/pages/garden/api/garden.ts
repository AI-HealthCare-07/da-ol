import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { mockGetGarden } from "./mock";

// 내 화단 응답 (명세 7-A GET /gardens/me, REQ-MED-006 · 화단 앨범 REQ-MED-020 · 포인트·꽃 종류 REQ-MED-022·023). 연속 기록(재경) 칸은 담당이 더합니다.
export type DayState = "flower" | "soil" | "empty"; // 꽃 / 빈 흙(다 못 먹은 지난날) / 빈 칸(예정 없음·오늘·미래)

export interface GardenDay {
  date: string; // YYYY-MM-DD
  state: DayState;
  flower_code: string | null; // 꽃 칸의 꽃 종류(flower_types.code). 기본 꽃·꽃이 아닌 칸은 null (2차, MED-023)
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
  point_balance: number; // 지금 포인트 (명세 7-H, MED-022). 헤더 `포인트`에 씀
  streak?: number; // 연속 기록(재경, REQ-MED-018). 서버가 아직 안 보내면 화면에서 숨김
  days: GardenDay[]; // 보는 달 1일 ~ 말일
  adherence: Adherence; // 보는 달과 상관없이 어제까지 7일·30일
}

// month("YYYY-MM")를 생략하면 이번 달. 가입한 달 ~ 이번 달 밖이면 서버가 VALIDATION_ERROR(422)
export function getGarden(month?: string): Promise<GardenResponse> {
  if (USE_MOCK) return mockGetGarden(month);
  const query = month ? `?month=${encodeURIComponent(month)}` : "";
  return api<GardenResponse>(`/gardens/me${query}`);
}

// 지난달 화단을 보고 있는지 (지난 화단은 꽃 배치를 바꿀 수 없어 꾸미기 버튼을 숨길 때 씀)
export function isPastMonth(garden: GardenResponse): boolean {
  return garden.month !== garden.today.slice(0, 7);
}

const EDIT_DAYS_BACK = 3; // 체크·취소할 수 있는 범위(오늘−3일 ~ 오늘, 명세 4장 PATCH /intakes)

// today에서 n일 전 날짜 (YYYY-MM-DD)
function daysBefore(today: string, n: number): string {
  const [y, m, d] = today.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d - n)).toISOString().slice(0, 10);
}

// 화단 날짜 칸을 눌렀을 때 열 홈(그날 약통) 주소. 누를 수 없는 날이면 null (REQ-MED-019, 와이어프레임 A-3)
// 이번 주(일~토)는 홈 요일 줄에서 고치므로, 아직 고칠 수 있는데 요일 줄에 없는 지난주 날짜만 누를 수 있습니다.
// → 오늘이 일요일이면 목·금·토, 월요일이면 금·토, 화요일이면 토. 수~토요일에는 없음
// 오늘은 기기 시계가 아니라 화단 응답의 today로만 판단합니다.
export function pillboxPath(date: string, today: string): string | null {
  const thisSunday = daysBefore(today, new Date(`${today}T00:00:00Z`).getUTCDay());
  return date >= daysBefore(today, EDIT_DAYS_BACK) && date < thisSunday ? `/?date=${date}` : null;
}

// 이번 달 화단을 볼 때, 고칠 수 있는 지난주 날짜가 지난달에 있는지 (월초에 지난달로 넘겨 보라고 안내할 때 씀)
// 고칠 수 있는 가장 이른 날(오늘−3일)이 지난달이면서 누를 수 있는 날이면 true. 가입한 달이면 넘겨 볼 지난달이 없어 false
export function hasEditableInPrevMonth({ month, today, prev_month }: GardenResponse): boolean {
  const oldest = daysBefore(today, EDIT_DAYS_BACK);
  return prev_month !== null && month === today.slice(0, 7) && oldest < `${month}-01` && pillboxPath(oldest, today) !== null;
}
