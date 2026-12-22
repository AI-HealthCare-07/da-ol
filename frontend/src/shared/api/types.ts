// API 명세(docs/planning/daol_API_명세서.md) 응답 모양. 칸 이름은 명세와 똑같이 씁니다.

export interface Me {
  user_id: number;
  nickname: string;
  email: string | null;
  name: string | null;
  birth_date: string | null;
  gender: "male" | "female" | null;
  profile_image_url: string | null;
  is_profile_completed: boolean;
  is_demo: boolean; // 2차 USER-014: 데모 계정으로 둘러보는 중
  created_at: string;
}

export interface KakaoLoginResponse {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  is_new_user: boolean;
  is_profile_completed: boolean;
  user: { user_id: number; nickname: string };
}

// ---- 5장 GET /home?date= ----
export type IntakeStatus = "pending" | "taken" | "missed";
export type SlotStatus = "done" | "due" | "late";

export interface HomeSlotItem {
  intake_id: number;
  prescription_id: number;
  prescription_item_id: number;
  drug_name: string;
  dose_text: string;
  condition_label: string;
  status: IntakeStatus;
  taken_at: string | null;
  schedule_id: number | null; // (2차) 그날 일과 종류의 시간표 행. [시각 수정]이 PATCH /dose-schedules에 씀 (REQ-MED-010)
  is_adjusted: boolean; // (2차) 회원이 직접 바꾼 시각이면 true
}

export interface HomeSlot {
  scheduled_time: string; // "08:30"
  slot_label: string | null; // 아침 식전 / 아침 식후 / … / 취침 전 / null(조건 모름). 같은 끼니·식전/식후 30분 이내는 한 칸
  slot_status: SlotStatus;
  items: HomeSlotItem[];
}

export interface DaySummary {
  log_date: string;
  done_count: number;
  total_count: number;
}

export interface HomeResponse {
  date: string;
  is_today: boolean;
  is_editable: boolean;
  uses_default_routine: boolean;
  has_active_prescription: boolean;
  week: { date: string; done_count: number; total_count: number; bloomed: boolean }[];
  day_summary: DaySummary;
  flower: { bloomed: boolean };
  next_dose: { scheduled_time: string; slot_label: string | null } | null;
  slots: HomeSlot[];
  as_needed_items: { prescription_item_id: number; drug_name: string; dose_text: string; condition_summary: string }[];
  schedule_check_items: {
    prescription_id: number;
    prescription_item_id: number;
    drug_name: string;
    dose_text: string;
    condition_summary: string;
    schedule_status: "needs_check";
    reason: "meal_unknown" | "timing_unknown" | "meal_skipped"; // 회차 사유 중 timing_unknown → meal_unknown → meal_skipped 순
    // meal_unknown·meal_skipped 약만 옴. 한 약에 두 사유가 섞일 수 있어 회차마다 reason을 봄
    conditions?: { condition_id: number; dose_no: number; reason: "meal_unknown" | "timing_unknown" | "meal_skipped"; timing: string | null; offset_min: number | null }[];
  }[];
  generating_guides: { prescription_id: number; hospital_name: string | null }[];
}

// ---- 4장 PATCH /intakes/{intake_id} ----
export interface IntakePatchResponse {
  intake_id: number;
  status: IntakeStatus;
  taken_at: string | null;
  day_summary: DaySummary;
  flower: { bloomed: boolean; just_bloomed: boolean };
}
