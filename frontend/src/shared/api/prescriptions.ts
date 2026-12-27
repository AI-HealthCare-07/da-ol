import { USE_MOCK } from "@/shared/config/env";
import { api } from "./client";

// ---- 6장 GET /drugs?q= (약 검색 자동완성) ----
export interface DrugSearchItem {
  drug_id: number;
  item_name: string;
  ingredient_name: string | null;
  company: string | null;
  is_oral: boolean | null;
  has_public_data: boolean;
  matched_by: "exact" | "prefix" | "similar" | "ingredient";
  similarity: number;
}

/** 상품명·성분명 검색. 성분명 결과는 상품명 결과 뒤에 matched_by "ingredient"로 붙음(명세 6장, #220). 공백을 뺀 1~50자, 직접 입력은 최대 10개(명세 기본값). 입력마다 부르지 않게 화면에서 300ms 디바운스 */
export const searchDrugs = (q: string, signal?: AbortSignal) =>
  api<{ items: DrugSearchItem[] }>(`/drugs?q=${encodeURIComponent(q)}&limit=10`, { signal });

// ---- 4장 POST /prescriptions (처방 직접 입력) ----
// 6장 확정 API(POST /scans/{scan_id}/confirm)와 같은 모양이라 B-2 확인 화면도 이 타입을 같이 씁니다.
export type DoseTiming = "after_meal" | "before_meal" | "bedtime";
// 복용 조건 버튼 순서·문구 (식전 → 식후 → 취침 전, #176). 직접 입력·B-2·복용 조건 고르기가 같이 씁니다.
export const DOSE_TIMING_OPTIONS: readonly { value: DoseTiming; label: string }[] = [
  { value: "before_meal", label: "식전" },
  { value: "after_meal", label: "식후" },
  { value: "bedtime", label: "취침 전" },
];
export type Meal = "breakfast" | "lunch" | "dinner";
// 끼니 버튼 순서·문구. 직접 입력·B-2·복용 조건 고르기가 같이 씁니다.
export const MEAL_OPTIONS: readonly { value: Meal; label: string }[] = [
  { value: "breakfast", label: "아침" },
  { value: "lunch", label: "점심" },
  { value: "dinner", label: "저녁" },
];

// 1회 용량 단위 버튼(숫자 + 단위, 와이어프레임 B-1-3). 직접 입력과 B-2 [+ 약 추가하기] 줄이 같이 씁니다.
export const DOSE_UNITS = ["정", "캡슐", "포", "mg", "mL"] as const;

/** 1회 용량 숫자 검사(서버 _check_dose_amount와 같은 규칙). 맞으면 빈 글자 */
export const doseAmountError = (amount: string) =>
  /^\d+(\.\d{1,3})?$/.test(amount) && Number(amount) > 0 ? "" : "0보다 큰 숫자로, 소수 셋째 자리까지 입력해 주세요";

export interface DoseInput {
  dose_no: number; // 1부터
  meal: Meal | null; // 식전·식후만, 취침 전은 null
  timing: DoseTiming;
  offset_min: number | null; // 식전·식후만 0~120, 취침 전은 null
}

export interface DrugInput {
  drug_id: number | null; // 검색에 없는 약은 null (이름 그대로 저장)
  drug_name: string;
  dose_per_time: { text: string; min: number; max: number; unit: string; parsed: true }; // 직접 입력은 min = max
  times_per_day: number; // 1~4, 필요시 약은 하루 최대 횟수
  total_days: number; // 1~365
  dosage: {
    parsed_by: "user";
    as_needed: boolean;
    doses: DoseInput[]; // 필요시 약은 []
    cycle: { type: "daily"; start_date: string };
  };
}

export interface ManualPrescriptionInput {
  drugs: DrugInput[]; // 1~20개. 병원명·메모는 1차 화면에 없음(2차)
}

export interface ManualPrescriptionCreated {
  prescription_id: number;
  source: "manual";
  status: "active";
  items: {
    prescription_item_id: number;
    drug_id: number | null;
    drug_name: string;
    dose_text: string;
    start_date: string;
    end_date: string;
    is_as_needed: boolean;
    schedule_status: "ok" | "needs_check" | null;
    schedules: { condition_id: number; dose_no: number; dose_time: string | null; condition_label: string }[];
  }[];
}

export const createManualPrescription = (body: ManualPrescriptionInput) =>
  api<ManualPrescriptionCreated>("/prescriptions", { method: "POST", body });


// ---- 5장 GET /prescriptions?tab= (내 약 목록) ----
export interface PrescriptionListItem {
  prescription_item_id: number;
  drug_id: number | null; // 이름 그대로 저장한 약(공공데이터에 없음)은 null
  drug_name: string; // drug_id가 있으면 공공데이터 이름, 없으면 처방전·입력 이름 (명세 5-0)
  ingredient_name: string | null; // 공공데이터에 없는 약은 null
  has_public_data: boolean;
  condition_summary: string; // 서버가 만든 문구 그대로 표시 (예: "1일 3회 식후 30분")
  start_date: string; // 이 약의 시작일. 오늘보다 뒤면 "○월 ○일부터"로 표시
  remaining_days: number; // 끝난 약은 0, 시작 전이면 총 일수
  is_as_needed: boolean;
  schedule_status: "ok" | "needs_check" | null; // 필요시 약은 시간표가 없어서 null
  reason: DoseReason | null; // 확인 필요 이유: 끼니만 모름 / 복용법 자체를 모름 / 일과에서 그 끼니를 안 먹음
  drowsiness_label: string | null; // 졸음·어지러움 주의 배지 문구 (예: "졸릴 수 있어요"). 해당 없으면 null (이슈 #77)
  missed_doses: number; // (2차) 끝난 약에서 체크하지 않은 회차 수. 0보다 크면 놓친 약 안내 (REQ-MED-010)
}

export interface PrescriptionSummary {
  prescription_id: number;
  source: "ocr" | "manual";
  hospital_name: string | null;
  prescribed_date: string | null;
  created_at: string;
  start_date: string;
  end_date: string;
  drug_count: number;
  needs_check_count: number;
  guide_status: string | null;
  items: PrescriptionListItem[];
}

export interface PrescriptionListResponse {
  items: PrescriptionSummary[]
  page: number;
  size: number;
  total: number;
}

export type PrescriptionTab = "active" | "ended";

export const getPrescriptions = (tab: PrescriptionTab, page = 1) =>
  api<PrescriptionListResponse>(`/prescriptions?tab=${tab}&page=${page}&size=20`);


// 확인 필요 이유 (명세 5-0·4-10). meal_skipped는 조건은 다 알지만 회원 일과에서 그 끼니를 먹지 않아 시각이 없음(2차)
export type DoseReason = "meal_unknown" | "timing_unknown" | "meal_skipped";

// ---- 5장 GET /prescription-items/{prescription_item_id} (약 상세) ----
// 회차 하나. 처방 상세(5장 GET /prescriptions/{id})의 doses와 같은 모양
export interface DoseDetail {
  condition_id: number;
  dose_no: number;
  condition_label: string; // 서버가 만든 문구 그대로 표시 (예: "아침 식후 30분")
  dose_time: string | null; // "08:30". 복용 조건 확인 필요 회차는 시각을 계산할 수 없어서 null
  schedule_status: "ok" | "needs_check";
  reason: DoseReason | null; // 오늘 일과 기준(주말 일과가 있으면 주말엔 주말 기준)
  schedule_id: number | null; // (2차) dose_time과 같은 시간표 행. 시각 수정(PATCH /dose-schedules)에 씀
  is_adjusted: boolean; // (2차) 회원이 직접 바꾼 시각이면 true
  schedules: DoseScheduleRow[]; // (2차) 평일·주말 시간표 행 전부. 주말 일과가 없으면 평일 하나
}

// 회차의 시간표 행 하나(일과 종류마다). C-2는 행마다 시각 수정 칸을 둠(#341 리뷰 질문 1)
export interface DoseScheduleRow {
  schedule_id: number;
  day_type: "weekday" | "weekend";
  dose_time: string | null; // 확인 필요 행은 null
  is_adjusted: boolean;
}

// 공공데이터 약 정보. 칸 이름은 drugs 컬럼 그대로. 비어 있는 칸은 null이고 화면은 그 섹션을 숨깁니다(명세 5장)
export interface DrugInfo {
  efficacy: string | null;
  usage_text: string | null;
  precautions: string | null;
  side_effects: string | null;
  storage_method: string | null;
  source_name: string; // drugs.data_source로 정해짐: e약은요 / 의약품 허가정보
  data_fetched_at: string; // 우리가 데이터를 받아 온 날. 하단에 "출처 · 기준일"로 표시 (REQ-MED-002)
}

// 약 한 줄의 공통 모양: 처방 상세의 items와 약 상세가 같이 씀.
// 이어받는 순서: PrescriptionListItem(약 카드) → PrescriptionItemBase(+ 기간·회차) → PrescriptionItemDetail(+ 처방 정보·공공데이터)
// 서버도 같은 방식(PrescriptionItemDetail → PrescriptionItemDetailResponse)으로 만들어서 칸이 같습니다.
export interface PrescriptionItemBase extends PrescriptionListItem {
  total_days: number;
  times_per_day: number | null;
  drug_name_raw: string; // 처방전·입력에 적힌 이름 그대로 (drug_name은 공공데이터 이름일 수 있음)
  dose_per_time: { text: string }; // 화면은 text("1정")만 씀. 서버는 min·max·unit도 보내지만 1차 화면에서 안 씀
  start_date: string;
  end_date: string;
  doses: DoseDetail[]; // 필요시 약은 []
}

// 약 상세 = 공통 모양 + 처방 정보·공공데이터. 처방 상세의 items에는 이 5칸이 없음
export interface PrescriptionItemDetail extends PrescriptionItemBase {
  prescription: { prescription_id: number; hospital_name: string | null; prescribed_date: string | null; created_at: string };
  company: string | null; // 공공데이터에 없는 약은 null
  image_url: string | null; // 낱알 이미지. 없으면 null이고 화면은 기본 약 그림
  drowsiness_lines: string[]; // 배지의 근거 줄(주의사항 원문 그대로). 배지가 없으면 []
  drug_info: DrugInfo | null; // 공공데이터에 없는 약은 통째로 null → "이 약은 안내 정보가 없어요"
}

// ---- 5장 GET /prescriptions/{prescription_id} (처방 상세) ----
// C-1에서 처방 묶음 헤더를 펼칠 때 부름. 약마다 회차별 복용 시각(doses)이 들어 있음
export interface PrescriptionDetail {
  prescription_id: number;
  source: "ocr" | "manual";
  hospital_name: string | null;
  prescribed_date: string | null;
  memo: string | null; // 직접 입력 메모. 1차 화면에는 입력 칸이 없어서 보통 null
  created_at: string;
  start_date: string;
  end_date: string;
  is_active: boolean; // 5-0 '복용 중'. 종료일이 오늘 이후인 약이 하나라도 있으면 true
  uses_default_routine: boolean; // 1차는 항상 true (생활 일과 설정은 2차)
  guide: { medication_status: string | null; lifestyle_status: string | null }; // 7-1 상태 값. 가이드 행이 없으면 null
  items: PrescriptionItemBase[]; // 처방전 줄 순서
}

// 다른 회원의 약이면 서버가 403이 아니라 404로 답합니다(있는지조차 알려 주지 않으려는 것, AGENTS.md 5장)
export const getPrescriptionItem = (prescriptionItemId: number) =>
  api<PrescriptionItemDetail>(`/prescription-items/${prescriptionItemId}`);

// 처방 하나 (getPrescriptions는 목록). 다른 회원의 처방이면 404
export const getPrescription = (prescriptionId: number) =>
  api<PrescriptionDetail>(`/prescriptions/${prescriptionId}`);

// 4-11 처방 관리. 생략한 칸은 유지하고 null은 값을 지웁니다.
export interface PrescriptionPatch {
  hospital_name?: string | null;
  prescribed_date?: string | null;
  memo?: string | null;
  items?: {
    prescription_item_id: number;
    dose_per_time?: { text: string };
    total_days?: number;
  }[];
}

export const updatePrescription = (id: number, body: PrescriptionPatch) =>
  api<PrescriptionDetail>(`/prescriptions/${id}`, { method: "PATCH", body });

export const deletePrescription = (id: number) =>
  api<void>(`/prescriptions/${id}`, { method: "DELETE" });

// ---- 6장 PATCH /dose-conditions/{condition_id} (복용 조건 고르기) ----
// B-2 이어서 고르기, A-2 홈 끼니 고르기, C-2 약 상세가 같이 씀. 보낸 칸만 바꾸는 부분 수정
export interface DoseConditionUpdate {
  timing?: DoseTiming; // null은 보내지 않음(고른 조건을 다시 '모름'으로 돌릴 수 없음)
  meal?: Meal | null; // 취침 전이면 보내지 않음
  offset_min?: number | null; // 식전·식후 0~120
}

export interface DoseConditionUpdated {
  condition_id: number;
  prescription_item_id: number;
  dose_no: number;
  meal: Meal | null;
  timing: DoseTiming | null;
  offset_min: number | null;
  parsed_by: "user";
  needs_confirm: boolean; // 아직 시각을 정할 수 없으면 true (예: 끼니만 골랐는데 식전·식후도 모름)
  dose_time: string | null; // "08:30"
  remaining_to_confirm: number; // 같은 처방에서 아직 확인이 필요한 회차 수. 0이면 B-2는 홈으로 (meal_skipped 회차는 세지 않음)
  reason: DoseReason | null; // dose_time이 없는 이유. meal_skipped면 needs_confirm false(더 고를 게 없음)
}

// 다른 회원의 조건이면 404. 같은 약의 다른 회차와 시각이 같으면 422 fields.timing "같은 복용 조건이 두 번 있어요"
export const updateDoseCondition = (conditionId: number, body: DoseConditionUpdate) =>
  api<DoseConditionUpdated>(`/dose-conditions/${conditionId}`, { method: "PATCH", body });

// ---- 4-10 PATCH /dose-schedules/{schedule_id} (복용 시각 직접 조정, REQ-MED-010) ----
// C-2 약 상세와 A-2 홈이 같이 씀. 경고가 있어도 저장되고 warning으로 알려 줌
export type DoseScheduleWarning = "after_meal_moved_before" | "before_meal_moved_after" | "order_changed";

export interface DoseScheduleAdjusted {
  schedule_id: number;
  prescription_item_id: number;
  dose_no: number;
  day_type: "weekday" | "weekend";
  applies_to: ("weekday" | "weekend")[]; // 주말 일과가 없으면 둘 다, 있으면 이 행의 일과 종류만
  adjusted_time: string | null; // null이면 계산된 시각으로 돌아감
  dose_time: string | null; // 지금 쓰는 시각
  warning: DoseScheduleWarning | null;
  applies_from: string | null; // 새 시각이 처음 쓰이는 날. 남은 복용 기록이 없으면 null
  visit_question_added: boolean; // 경고가 있어 진료 준비 질문이 있으면 true
}

// 422 fields.adjusted_time: 형식, 같은 약 다른 회차와 같은 시각, 확인 필요 회차, 끝난 약. 다른 회원이면 404
export const updateDoseSchedule = (scheduleId: number, adjustedTime: string | null) =>
  USE_MOCK
    ? mockUpdateDoseSchedule(scheduleId, adjustedTime)
    : api<DoseScheduleAdjusted>(`/dose-schedules/${scheduleId}`, { method: "PATCH", body: { adjusted_time: adjustedTime } });

// 가짜 모드(VITE_USE_MOCK=true): 홈 예시 약의 시각 수정. 08:00 전이면 식후 경고를 흉내 내고, 적용일은 내일
function mockUpdateDoseSchedule(scheduleId: number, adjustedTime: string | null): Promise<DoseScheduleAdjusted> {
  const tomorrow = new Date(Date.now() + 9 * 3600_000 + 86400_000).toISOString().slice(0, 10);
  const warn = adjustedTime !== null && adjustedTime < "08:00";
  return Promise.resolve({
    schedule_id: scheduleId,
    prescription_item_id: 0,
    dose_no: 1,
    day_type: "weekday",
    applies_to: ["weekday", "weekend"],
    adjusted_time: adjustedTime,
    dose_time: adjustedTime ?? "08:30",
    warning: warn ? "after_meal_moved_before" : null,
    applies_from: tomorrow,
    visit_question_added: warn,
  });
}
