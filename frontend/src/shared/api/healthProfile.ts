import { api } from "./client";

// ---- 4장 GET·PUT /users/me/health-profile ----
export type ConditionCode = "hypertension" | "diabetes" | "dyslipidemia" | "heart" | "kidney" | "liver" | "other";

export interface ConditionItem {
  condition_code: ConditionCode;
  condition_text?: string | null; // other일 때만 (1~200자)
}

export interface HealthProfileInput {
  height_cm: number | null; // 50~250, 소수 1자리
  weight_kg: number | null; // 10~300, 소수 1자리
  conditions: ConditionItem[]; // 빈 배열 = 없음. 기타는 5개까지
  allergies: string | null; // 0~200자
  is_pregnant_or_nursing: boolean | null; // 여성 회원만, 그 외는 null
  is_smoker: boolean | null;
  drinks_per_week: number | null; // 0~7
  exercise_per_week: number | null; // 0~7
}

export interface HealthProfile extends HealthProfileInput {
  is_registered: boolean; // false면 아직 입력 전 (나머지 칸은 비어 있음)
  updated_at: string | null;
}

export const getHealthProfile = () => api<HealthProfile>("/users/me/health-profile");

/** 전체 교체 저장. 응답은 GET과 같은 모양 */
export const saveHealthProfile = (body: HealthProfileInput) =>
  api<HealthProfile>("/users/me/health-profile", { method: "PUT", body });
