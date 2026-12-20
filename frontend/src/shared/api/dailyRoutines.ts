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
