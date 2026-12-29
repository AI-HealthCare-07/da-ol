import type { AdherenceWindow, TimeSlot, Weekday } from "../api/stats";

// 통계 탭 세 개가 같이 쓰는 문구. 숫자와 "기록이 없어요"만 씁니다(복용을 다그치거나 권하는 문구 없음, REQ-NFR-018).
export const NO_RECORD = "기록이 없어요";

export const SLOT_LABEL: Record<TimeSlot, string> = {
  morning: "아침",
  lunch: "점심",
  dinner: "저녁",
  bedtime: "취침 전",
};

export const WEEKDAY_LABEL: Record<Weekday, string> = {
  mon: "월",
  tue: "화",
  wed: "수",
  thu: "목",
  fri: "금",
  sat: "토",
  sun: "일",
};

export function percentLabel(rate: AdherenceWindow): string {
  return rate.percent === null ? NO_RECORD : `${rate.percent}%`;
}
