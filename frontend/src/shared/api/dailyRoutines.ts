import { api } from "./client";

// ---- 4-10 GET /users/me/daily-routines ----
/** 시각은 "HH:MM"(KST). 끼니 null = 먹지 않음 */
export interface Routine {
  wake_time: string;
  breakfast_time: string | null;
  lunch_time: string | null;
  dinner_time: string | null;
  sleep_time: string;
}

export interface DailyRoutines {
  uses_default_routine: boolean;
  /** 입력 전이면 weekday에 기본 일과, weekend는 주말을 따로 입력하지 않았으면 null(평일 값을 씀) */
  routines: { weekday: Routine; weekend: Routine | null };
  updated_at: string | null;
}

export const getDailyRoutines = () => api<DailyRoutines>("/users/me/daily-routines");

// ---- 4-10 POST /users/me/daily-routines/preview, PUT /users/me/daily-routines ----
export interface RoutinesInput {
  weekday: Routine;
  weekend: Routine | null; // null = 주말에도 평일 값
}

/** 새 일과로 시각·상태가 바뀌는 회차 하나 (미리 보기, DB는 안 바뀜) */
export interface RoutineChange {
  schedule_id: number | null; // 주말 일과를 처음 넣으면 주말 행이 아직 없어 null
  prescription_item_id: number;
  drug_name: string;
  dose_no: number;
  day_type: "weekday" | "weekend";
  timing: string | null;
  meal: string | null;
  offset_min: number | null;
  before_time: string | null; // 지금 쓰는 시각(조정값 우선)
  after_time: string | null; // 새 계산 시각. needs_check면 null
  after_status: "ok" | "needs_check";
  reason: "meal_unknown" | "meal_skipped" | "timing_unknown" | null;
  adjusted_time: string | null; // 직접 조정한 시각이 있으면 회원이 '조정 유지/새 계산' 중 고름
  use_calculated_id: number | null; // 새 계산을 고르면 use_calculated에 넣을 id. 평일 행을 따르는 주말 회차는 평일 행 id
}

export const previewDailyRoutines = (routines: RoutinesInput) =>
  api<{ changes: RoutineChange[] }>("/users/me/daily-routines/preview", { method: "POST", body: { routines } });

/** 전체 교체 저장. use_calculated = 직접 조정 대신 새 계산을 고른 schedule_id */
export const saveDailyRoutines = (routines: RoutinesInput, useCalculated: number[] = []) =>
  api<DailyRoutines & { changed_count: number }>("/users/me/daily-routines", {
    method: "PUT",
    body: { routines, use_calculated: useCalculated },
  });
