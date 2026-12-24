import { api } from "@/shared/api/client";
import type { Meal } from "@/shared/api/prescriptions";
import { USE_MOCK } from "@/shared/config/env";
import { mockGetGuides, mockGetPrescriptionGuides, mockRegenerateGuides, mockRetryGuides } from "./mock";

// 명세 7장 가이드 API. D-1 가이드 목록, D-2 복약·생활습관 가이드에서만 씁니다.

export type GuideStatus = "generating" | "verifying" | "completed" | "completed_with_replacements" | "failed";
export type Check = null | "fallback" | "verified"; // null(표시 없음), fallback(확인 필요), verified(출처 확인됨, 2차 VERI-006 · 복약 가이드만)
export type Source = { drug_id: number; name: string } | { rag_document_id: number; name: string };
export type DatedSource = Source & { data_fetched_at: string };

export interface DosePerTime {
  text: string;
  min: number | null;
  max: number | null;
  unit: string | null;
  parsed: boolean;
}

export interface HowToTake {
  dose_per_time: DosePerTime;
  times_per_day: number | null;
  total_days: number | null;
  as_needed: boolean; // 필요시 약이면 true. times_per_day는 하루 최대 횟수 (명세 7-1, 12/09 회의 안건 5)
  dose_times: string[]; // 필요시 약·확인 필요 회차는 빈 목록
  skipped_meals: Meal[]; // 오늘 일과에서 먹지 않는 끼니의 회차(meal_skipped). 없으면 빈 목록 (명세 7-1)
  unconfirmed_dose_nos: number[]; // 끼니나 복용법을 몰라 시각이 없는 회차 번호. 없으면 빈 목록 (명세 7-1)
  easy_text: string;
}

export interface TextItem {
  item_id: string;
  text: string;
  sources: Source[];
  check: Check;
}

export interface SideEffectItem {
  item_id: string;
  symptom: string; // "어지러움, 두통"처럼 묶여 올 수 있음. 받은 그대로 한 줄로 표시
  what_to_do: string;
  sources: Source[];
  check: Check;
}

export interface MedicationDrug {
  prescription_item_id: number;
  drug_name: string;
  has_public_data: boolean;
  how_to_take: HowToTake;
  cautions: TextItem[];
  side_effects: SideEffectItem[];
  see_doctor_if: TextItem[];
}

export interface MedicationContent {
  drugs: MedicationDrug[];
  sources: DatedSource[];
}

export interface LifestyleItem {
  item_id: string;
  topic: string;
  prescription_item_id: number;
  drug_id: number;
  drug_name: string;
  text: string;
  my_situation: string | null; // 공통 카드는 null
  source_text: string[];
  is_contraindication: boolean;
  sources: Source[];
  check: Check;
}

export interface LifestyleContent {
  rules_version: string;
  topics: string[]; // 건강 프로필 주제 먼저, 공통은 마지막
  items: LifestyleItem[];
  sources: DatedSource[];
}

export interface FallbackDrug {
  prescription_item_id: number;
  drug_name: string;
  efficacy: string | null;
  usage_text: string | null;
  precautions: string | null;
  data_fetched_at: string | null;
}

export type InProgress = { guide_id: number; status: "generating" | "verifying" };
export type Done<C> = {
  guide_id: number;
  status: "completed" | "completed_with_replacements";
  created_at: string;
  content: C;
};
// regen_left: 오늘(KST) 남은 '다시 만들기' 횟수 0~3 (2차 GUIDE-005, 명세 7-1·7-2-1). 다 만든 복약 가이드에만 옵니다.
export type MedicationDone = Done<MedicationContent> & { regen_left: number };
export type MedicationGuide =
  | InProgress
  | MedicationDone
  | { guide_id: number | null; status: "failed"; fallback?: { drugs: FallbackDrug[] } };
export type LifestyleGuide = InProgress | Done<LifestyleContent> | { guide_id: number | null; status: "failed" };

export interface GuideResponse {
  prescription_id: number;
  is_outdated: boolean | null;
  used_default_profile: boolean | null;
  disclaimer: string | null;
  medication: MedicationGuide;
  lifestyle: LifestyleGuide;
}

export interface GuideListItem {
  prescription_id: number;
  hospital_name: string | null;
  prescribed_date: string | null; // 직접 입력한 처방은 null
  drug_count: number;
  status: GuideStatus; // 복약 가이드 기준
  is_outdated: boolean;
  created_at: string;
}

export interface GuideListResponse {
  items: GuideListItem[];
  page: number;
  size: number;
  total: number;
}

export interface GuideRetryResponse {
  prescription_id: number;
  medication: { guide_id: number; status: GuideStatus };
  lifestyle: { guide_id: number; status: GuideStatus };
}

/** 폴링을 멈춰도 되는 상태 (명세 7-1 비고) */
export function isDone(status: GuideStatus): boolean {
  return status === "completed" || status === "completed_with_replacements" || status === "failed";
}

// 7-3. size는 서버 최대값(100, guide_routers.py le=100)으로 불러 목록이 잘리지 않게 합니다.
export function getGuides(): Promise<GuideListResponse> {
  if (USE_MOCK) return mockGetGuides();
  return api<GuideListResponse>("/guides?page=1&size=100");
}

// 7-1
export function getPrescriptionGuides(id: number, signal?: AbortSignal): Promise<GuideResponse> {
  if (USE_MOCK) return mockGetPrescriptionGuides(id);
  return api<GuideResponse>(`/prescriptions/${id}/guides`, { signal });
}

// 7-2 (202). 이후 진행 상태는 7-1로 확인
export function retryGuides(id: number): Promise<GuideRetryResponse> {
  if (USE_MOCK) return mockRetryGuides(id);
  return api<GuideRetryResponse>(`/prescriptions/${id}/guides/retry`, { method: "POST" });
}

// 7-2-1 다시 만들기 (202, 2차 GUIDE-005). 응답 모양은 7-2와 같고, 이후 진행 상태는 7-1로 확인
export function regenerateGuides(id: number): Promise<GuideRetryResponse> {
  if (USE_MOCK) return mockRegenerateGuides(id);
  return api<GuideRetryResponse>(`/prescriptions/${id}/guides/regenerate`, { method: "POST" });
}
