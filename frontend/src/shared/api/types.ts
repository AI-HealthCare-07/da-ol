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
  is_partner: boolean; // 2차 NOTI-006: 파트너 초대 링크로 간단 가입. 추가 정보 입력 전이면 /partner로 보냄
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
  flower: { bloomed: boolean; flower_code: string | null }; // flower_code: 핀 꽃 종류, 기본 꽃·안 핌은 null (2차, MED-023)
  point_balance: number; // 지금 포인트 (홈 헤더, 2차 MED-022). 음수일 수 있음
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

// ---- 7-H 포인트·꽃 상점 (2차, REQ-MED-022·023) ----
export type PointReason = "flower_complete" | "flower_cancel" | "streak_bonus" | "shop_purchase" | "demo_grant";

export interface PointLogRow {
  point_log_id: number;
  date: string; // YYYY-MM-DD
  reason: PointReason;
  amount: number; // + 적립 / − 사용·취소
  balance_after: number;
  item_name: string | null; // 구매일 때만
}

export interface PointsResponse {
  point_balance: number; // 음수일 수 있음
  logs: PointLogRow[]; // 최근 순 50개
}

export interface ShopItem {
  flower_type_id: number;
  code: string;
  name: string;
  image_path: string; // public/flowers/*.svg
  price_points: number | null; // 기본 꽃은 null
  is_default: boolean;
  owned: boolean;
  purchasable: boolean;
  points_short: number; // 모자란 포인트 (0 이상)
  lock_reason: string | null; // 해금 조건 문장
}

export interface ShopItemsResponse {
  point_balance: number;
  next_flower_type_id: number | null; // null = 기본 꽃
  items: ShopItem[];
}

export interface PurchaseResponse {
  user_item_id: number;
  flower_type_id: number;
  point_balance: number;
}

// ---- 7-G 파트너 미복용 알림 (2차, REQ-NOTI-006) ----
export type PartnerStatus = "invited" | "active" | "paused";
export type PausedReason = "token_expired" | "consent_withdrawn";

export interface PartnerInviteResponse {
  partner_link_id: number;
  invite_url: string;
  invite_expires_at: string;
}

/** 초대 화면용. 닉네임만(이름·건강 정보 없음) */
export interface PartnerInvitePreview {
  member_nickname: string;
  invite_expires_at: string;
}

export interface PartnerAcceptBody {
  agree_terms: boolean;
  agree_privacy: boolean;
  agree_partner_receive: boolean;
}

export interface PartnerLinkAsMember {
  partner_link_id: number;
  status: PartnerStatus;
  partner_nickname: string | null;
  invite_url: string | null; // 초대 중일 때만
  invite_expires_at: string | null;
  paused_reason: PausedReason | null; // 잠시 꺼졌을 때만
}

export interface PartnerLinksResponse {
  as_member: PartnerLinkAsMember | null;
  as_partner: { partner_link_id: number; member_nickname: string }[];
  kakao_consented: boolean;
}
