import { ApiError } from "./client";
import type {
  HomeResponse,
  HomeSlotItem,
  IntakePatchResponse,
  PartnerInvitePreview,
  PartnerInviteResponse,
  PartnerLinksResponse,
  PointLogRow,
  PointsResponse,
  PurchaseResponse,
  ShopItem,
  ShopItemsResponse,
} from "./types";

// 홈 3D 시안(v16)과 같은 예시: 아침·점심·저녁 다올정, 점심에 4개 더, 취침 전 새싹캡슐
let nextId = 3000;
const item = (drug: string, dose: string, label: string, taken: boolean): HomeSlotItem => ({
  intake_id: nextId++,
  prescription_id: 512,
  prescription_item_id: 1300 + nextId,
  drug_name: drug,
  dose_text: dose,
  condition_label: label,
  status: taken ? "taken" : "pending",
  taken_at: null,
  schedule_id: 9000 + nextId,
  is_adjusted: false,
});

const INITIAL_POINTS = 500;

export const mockHome: HomeResponse = {
  date: "2026-11-20",
  is_today: true,
  is_editable: true,
  uses_default_routine: true,
  has_active_prescription: true,
  week: [
    { date: "2026-11-15", done_count: 0, total_count: 0, bloomed: false },
    { date: "2026-11-16", done_count: 6, total_count: 8, bloomed: false }, // 오늘−4일: 보기만(체크 기간 밖)
    { date: "2026-11-17", done_count: 8, total_count: 8, bloomed: true },
    { date: "2026-11-18", done_count: 6, total_count: 8, bloomed: false },
    { date: "2026-11-19", done_count: 8, total_count: 8, bloomed: true },
    { date: "2026-11-20", done_count: 2, total_count: 8, bloomed: false },
    { date: "2026-11-21", done_count: 0, total_count: 8, bloomed: false }, // 오늘 이후: 미리 만든 기록 수만
  ],
  day_summary: { log_date: "2026-11-20", done_count: 2, total_count: 8 },
  flower: { bloomed: false, flower_code: null },
  point_balance: INITIAL_POINTS,
  next_dose: { scheduled_time: "19:00", slot_label: "저녁 식후" },
  slots: [
    { scheduled_time: "08:30", slot_label: "아침 식후", slot_status: "done", items: [item("다올정 10mg", "1정", "아침 식후 30분", true)] },
    {
      scheduled_time: "13:00",
      slot_label: "점심 식후",
      slot_status: "late",
      items: [
        item("다올정 10mg", "1정", "점심 식후 30분", true),
        item("물방울정 500mg", "1정", "점심 식후 30분", false),
        item("햇살정 5mg", "1정", "점심 식후 30분", false),
        item("구름정 20mg", "1정", "점심 식후 30분", false),
        item("바람정 100mg", "0.5정", "점심 식후 30분", false),
      ],
    },
    { scheduled_time: "19:00", slot_label: "저녁 식후", slot_status: "due", items: [item("다올정 10mg", "1정", "저녁 식후 30분", false)] },
    { scheduled_time: "23:00", slot_label: "취침 전", slot_status: "due", items: [item("새싹캡슐", "1캡슐", "취침 전", false)] },
  ],
  as_needed_items: [],
  schedule_check_items: [],
  generating_guides: [],
};

// ---- 가짜 모드 상태: 체크한 내용을 새로고침 전까지 날짜마다 기억합니다 ----
// 서버처럼 날짜마다 복용 기록 번호(intake_id)가 달라서, 지난 날짜를 체크해도 그날 약통만 바뀝니다.
const MOCK_TODAY = mockHome.date;
const MOCK_VIEW_FROM = "2026-11-14"; // 오늘−6일
const MOCK_EDIT_FROM = "2026-11-17"; // 오늘−3일

let mockWeek = structuredClone(mockHome.week); // 요일 줄은 날짜와 상관없이 하나
const mockDays = new Map<string, HomeResponse>([[MOCK_TODAY, structuredClone(mockHome)]]);
// 그날 꽃으로 받은 포인트(명세 7-H). 꽃이 지면 받은 만큼만 빼고, 지난 날짜로 핀 꽃은 0P
const awarded = new Map<string, number>([
  ["2026-11-17", 5],
  ["2026-11-19", 5],
]);

// 지난 날짜 약통: 오늘 예시를 복사해 그날 week 값만큼 앞 칸부터 먹은 것으로, 나머지는 missed. 기록 번호는 날짜마다 다르게
function pastDay(date: string): HomeResponse {
  const day = structuredClone(mockHome);
  const w = mockWeek.find((x) => x.date === date) ?? { date, done_count: 0, total_count: 0, bloomed: false };
  const idOffset = (Number(MOCK_TODAY.slice(8)) - Number(date.slice(8))) * 100; // 11/19면 +100, 11/18이면 +200
  let left = w.done_count;
  day.date = date;
  day.is_today = false;
  day.is_editable = date >= MOCK_EDIT_FROM;
  day.day_summary = { log_date: date, done_count: w.done_count, total_count: w.total_count };
  day.flower = { bloomed: w.bloomed, flower_code: null };
  day.next_dose = null;
  day.schedule_check_items = [];
  day.slots =
    w.total_count === 0
      ? []
      : day.slots.map((s) => {
          const items = s.items.map((i) => {
            const taken = left-- > 0;
            return { ...i, intake_id: i.intake_id + idOffset, status: taken ? ("taken" as const) : ("missed" as const), taken_at: null };
          });
          return { ...s, items, slot_status: items.every((i) => i.status === "taken") ? ("done" as const) : ("late" as const) };
        });
  return day;
}

// GET /home?date= 흉내 (명세 5장): 오늘−6일 ~ 오늘만, 그 밖은 422
export function mockGetHome(date: string = MOCK_TODAY): Promise<HomeResponse> {
  if (!(date >= MOCK_VIEW_FROM && date <= MOCK_TODAY)) {
    return Promise.reject(
      new ApiError(422, { code: "VALIDATION_ERROR", message: "입력한 내용을 확인해 주세요", fields: { date: "오늘부터 6일 전까지만 볼 수 있어요" } }),
    );
  }
  if (!mockDays.has(date)) mockDays.set(date, pastDay(date));
  return Promise.resolve({ ...structuredClone(mockDays.get(date)!), week: structuredClone(mockWeek), point_balance: points.balance });
}

// PATCH /intakes/{intake_id} 흉내 (명세 4장): 같은 상태를 다시 보내면 그대로, 그날 기록이 모두 taken이면 꽃이 핌
// 취소하면 오늘은 pending, 지난 날짜는 missed. 포인트는 오늘 핀 꽃만 5P, 꽃이 지면 그 꽃으로 받은 만큼 뺌 (명세 7-H)
export function mockPatchIntake(intakeId: number, status: "taken" | "pending"): Promise<IntakePatchResponse> {
  const found = [...mockDays.values()].find((d) => d.slots.some((s) => s.items.some((i) => i.intake_id === intakeId)));
  if (!found) return Promise.reject(new ApiError(404, { code: "NOT_FOUND", message: "복용 기록을 찾을 수 없어요" }));
  const next = structuredClone(found);
  const items = next.slots.flatMap((s) => s.items);
  const target = items.find((i) => i.intake_id === intakeId)!;
  const isToday = next.date === MOCK_TODAY;

  const want = status === "taken" ? "taken" : isToday ? "pending" : "missed";
  if (target.status !== want) {
    target.status = want;
    target.taken_at = want === "taken" ? new Date().toISOString() : null;
  }
  const done = items.filter((i) => i.status === "taken").length;
  const bloomed = items.length > 0 && done === items.length;
  const justBloomed = bloomed && !next.flower.bloomed;

  next.day_summary = { log_date: next.date, done_count: done, total_count: items.length };
  if (justBloomed && isToday) {
    addPoints(5, "flower_complete", next.date);
    awarded.set(next.date, 5);
  }
  if (!bloomed && next.flower.bloomed && (awarded.get(next.date) ?? 0) > 0) {
    addPoints(-(awarded.get(next.date) ?? 0), "flower_cancel", next.date);
    awarded.delete(next.date);
  }
  next.flower = { bloomed, flower_code: bloomed ? (justBloomed ? nextFlowerCode() : next.flower.flower_code) : null };
  mockWeek = mockWeek.map((w) => (w.date === next.date ? { ...w, done_count: done, total_count: items.length, bloomed } : w));
  mockDays.set(next.date, next);

  return Promise.resolve({
    intake_id: target.intake_id,
    status: target.status,
    taken_at: target.taken_at,
    day_summary: next.day_summary,
    flower: { bloomed, just_bloomed: justBloomed },
  });
}

// ---- 7-H 포인트·꽃 상점 흉내 (2차, REQ-MED-022·023): 새로고침 전까지 잔액·산 꽃·다음 꽃을 기억합니다 ----
// 상품은 서버 마이그레이션의 5개와 같고, 가짜 모드 오늘(11/20)에는 포인세티아 판매를 예고합니다.
const SHOP: Omit<ShopItem, "owned" | "purchasable" | "points_short" | "lock_reason">[] = [
  { flower_type_id: 1, code: "daisy", name: "데이지", image_path: "/flowers/daisy.svg", price_points: null, is_default: true },
  { flower_type_id: 2, code: "tulip", name: "튤립", image_path: "/flowers/tulip.svg", price_points: 100, is_default: false },
  { flower_type_id: 3, code: "sunflower", name: "해바라기", image_path: "/flowers/sunflower.svg", price_points: 200, is_default: false },
  { flower_type_id: 4, code: "poinsettia", name: "포인세티아", image_path: "/flowers/poinsettia.svg", price_points: 200, is_default: false },
  { flower_type_id: 5, code: "pine_bonsai", name: "소나무 분재", image_path: "/flowers/pine_bonsai.svg", price_points: 1000, is_default: false },
];
const LOCKED: Record<string, string> = { poinsettia: "12월 판매 예정", pine_bonsai: "연속 기록 7일을 채우면 살 수 있어요" };

let nextLogId = 100;
const points = {
  balance: INITIAL_POINTS,
  owned: new Set<number>(),
  next: null as number | null,
  logs: [
    { point_log_id: nextLogId++, date: "2026-11-17", reason: "flower_complete", amount: 5, balance_after: INITIAL_POINTS - 5, item_name: null },
    { point_log_id: nextLogId++, date: "2026-11-19", reason: "flower_complete", amount: 5, balance_after: INITIAL_POINTS, item_name: null },
  ] as PointLogRow[], // 오래된 순으로 쌓고 응답 때 뒤집음
};

function addPoints(amount: number, reason: PointLogRow["reason"], date: string, itemName: string | null = null) {
  points.balance += amount;
  points.logs.push({ point_log_id: nextLogId++, date, reason, amount, balance_after: points.balance, item_name: itemName });
}

function nextFlowerCode(): string | null {
  return SHOP.find((i) => i.flower_type_id === points.next)?.code ?? null;
}

export function mockGetPoints(): Promise<PointsResponse> {
  return Promise.resolve({ point_balance: points.balance, logs: [...points.logs].reverse().slice(0, 50) });
}

export function mockGetShopItems(): Promise<ShopItemsResponse> {
  const items = SHOP.map((i) => {
    const owned = i.is_default || points.owned.has(i.flower_type_id);
    const lock = owned ? null : (LOCKED[i.code] ?? null);
    const short = owned ? 0 : Math.max(0, (i.price_points ?? 0) - points.balance);
    return { ...i, owned, lock_reason: lock, points_short: short, purchasable: !owned && !lock && short === 0 };
  });
  return Promise.resolve({ point_balance: points.balance, next_flower_type_id: points.next, items });
}

export function mockPurchase(flowerTypeId: number): Promise<PurchaseResponse> {
  const item = SHOP.find((i) => i.flower_type_id === flowerTypeId);
  const conflict = (code: string, message: string) => Promise.reject(new ApiError(409, { code, message }));
  if (!item) return Promise.reject(new ApiError(404, { code: "NOT_FOUND", message: "상품을 찾을 수 없어요" }));
  if (item.is_default || points.owned.has(flowerTypeId)) return conflict("ITEM_ALREADY_OWNED", "이미 가진 꽃이에요");
  if (LOCKED[item.code]) return conflict("ITEM_NOT_AVAILABLE", "지금은 살 수 없는 상품이에요");
  if (points.balance < (item.price_points ?? 0)) return conflict("POINTS_NOT_ENOUGH", "포인트가 모자라요");
  points.owned.add(flowerTypeId);
  addPoints(-(item.price_points ?? 0), "shop_purchase", MOCK_TODAY, item.name);
  return Promise.resolve({ user_item_id: flowerTypeId, flower_type_id: flowerTypeId, point_balance: points.balance });
}

export function mockSetNextFlower(flowerTypeId: number | null): Promise<{ next_flower_type_id: number | null }> {
  const item = SHOP.find((i) => i.flower_type_id === flowerTypeId);
  if (flowerTypeId !== null && (!item || item.code === "pine_bonsai" || !(item.is_default || points.owned.has(flowerTypeId)))) {
    return Promise.reject(
      new ApiError(422, { code: "VALIDATION_ERROR", message: "입력한 내용을 확인해 주세요", fields: { flower_type_id: "가진 꽃만 고를 수 있어요" } }),
    );
  }
  points.next = item && !item.is_default ? item.flower_type_id : null;
  return Promise.resolve({ next_flower_type_id: points.next });
}

// ---- 7-G 파트너 미복용 알림 (2차, REQ-NOTI-006) ----
// VITE_MOCK_PARTNER=invited·active·paused면 그 상태로 시작합니다(기본: 연결 없음). 카카오 추가 동의는 한 것으로 봅니다.
const MOCK_INVITE_URL = `${window.location.origin}/partner/invite/mocktoken`;
const inHours = (h: number) => new Date(Date.now() + h * 3600_000).toISOString();
function startPartner(): PartnerLinksResponse {
  const start = import.meta.env.VITE_MOCK_PARTNER as string | undefined;
  const base = { partner_link_id: 1, partner_nickname: "딸", invite_url: null, invite_expires_at: null, paused_reason: null };
  const asMember =
    start === "invited"
      ? { ...base, status: "invited" as const, partner_nickname: null, invite_url: MOCK_INVITE_URL, invite_expires_at: inHours(24) }
      : start === "active"
        ? { ...base, status: "active" as const }
        : start === "paused"
          ? { ...base, status: "paused" as const, paused_reason: "token_expired" as const }
          : null;
  return { as_member: asMember, as_partner: [{ partner_link_id: 2, member_nickname: "엄마" }], kakao_consented: true };
}
let partner = startPartner();

export function mockGetPartnerLinks(): Promise<PartnerLinksResponse> {
  return Promise.resolve(structuredClone(partner));
}

export function mockCreatePartnerInvite(): Promise<PartnerInviteResponse> {
  const expires = inHours(24);
  partner.as_member = {
    partner_link_id: 1,
    status: "invited",
    partner_nickname: null,
    invite_url: MOCK_INVITE_URL,
    invite_expires_at: expires,
    paused_reason: null,
  };
  return Promise.resolve({ partner_link_id: 1, invite_url: MOCK_INVITE_URL, invite_expires_at: expires });
}

export function mockEndPartnerLink(partnerLinkId: number): Promise<void> {
  if (partner.as_member?.partner_link_id === partnerLinkId) partner.as_member = null;
  partner = { ...partner, as_partner: partner.as_partner.filter((l) => l.partner_link_id !== partnerLinkId) };
  return Promise.resolve();
}

export function mockSaveKakaoConsent(): Promise<void> {
  partner.kakao_consented = true;
  if (partner.as_member?.status === "paused") partner.as_member = { ...partner.as_member, status: "active", paused_reason: null };
  return Promise.resolve();
}

export function mockPreviewPartnerInvite(token: string): Promise<PartnerInvitePreview> {
  if (token === "expired") return Promise.reject(new ApiError(410, { code: "INVITE_EXPIRED", message: "초대가 만료되었어요. 다시 초대를 요청해 주세요" }));
  return Promise.resolve({ member_nickname: "엄마", invite_expires_at: inHours(20) });
}

export function mockAcceptPartnerInvite(): Promise<{ partner_link_id: number; member_nickname: string }> {
  partner = { ...partner, as_partner: [{ partner_link_id: 2, member_nickname: "엄마" }] };
  return Promise.resolve({ partner_link_id: 2, member_nickname: "엄마" });
}
