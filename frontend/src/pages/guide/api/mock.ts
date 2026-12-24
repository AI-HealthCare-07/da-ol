import { ApiError } from "@/shared/api/client";
import { FALLBACK_FIXED_TEXT } from "./constants";
import type {
  GuideListResponse,
  GuideResponse,
  GuideRetryResponse,
  MedicationDrug,
  Source,
  TextItem,
} from "./guide";

// VITE_USE_MOCK=true일 때 쓰는 가이드 가짜 데이터. 약·병원 이름은 모두 가상입니다.
// 문장은 백엔드 테스트 fixture(app/tests/guide/fixtures/*/case01.json)와
// 가짜 API 예시(app/apis/v1/examples/guide_chat_examples.py)에서만 옮겼습니다.
// 검증에 걸린 항목(d1-c1, d1-c2, d2-c2, d2-c3)은 공공데이터 원문으로 바뀌므로 가상 문장으로 대신합니다.
// 백엔드 apply_fallbacks()(#189)는 한 약의 같은 칸에서 처음 걸린 항목만 원문 전체(여러 줄, 최대 3000자)로 바꾸고
// 나머지 걸린 항목은 뺍니다(같은 원문 반복 방지, #189 리뷰). 그래서 d1-c2, d2-c3은 목록에 없고, 남은 d1-c1·d2-c2는 원문 + '원문 그대로'로 보입니다.
// 아래 항목은 화면 확인용으로 검증에 걸린 것으로 둔 가상 사례입니다(fixture에는 없음).
// - d1-h2: 병원에 가야 할 증상은 원문이 없어 고정 문구로 바뀜 → 본문 없이 '확인이 필요해요'만 보임
// - d2-s1: 부작용은 원문으로, 대처는 고정 문구로 바뀜 → '원문 그대로'
// - l5: 금기 카드는 빠지지 않고 고정 문장(lifestyle_guide.py FALLBACK_CONTRA_TEXT) + my_situation null + check: fallback으로 옴 → '확인이 필요해요'
// 복약 가이드에서 걸리지 않은 항목은 출처가 모두 그 약의 공공데이터라 check: verified('출처 확인됨', VERI-006 2차, 명세 7-1)로 옵니다.
// 생활습관 카드는 2차에 verified를 쓰지 않아 null입니다.

const DISCLAIMER = "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다.";
const FALLBACK_SOURCE_TEXT = Array.from({ length: 8 }, (_, i) => `${i + 1}) 가상 주의사항 원문 ${i + 1}번째 줄이에요. 실제로는 공공데이터 원문이 들어가요.`).join("\n");
const KEEP_WHAT_TO_DO = "증상이 계속되면 의사·약사에게 알려 주세요.";
const FALLBACK_WHAT_TO_DO = "증상이 계속되면 의사·약사에게 알려 주세요"; // medication_guide.py FALLBACK_WHAT_TO_DO

const eDrugSource = (no: number): Source => ({ drug_id: 1200 + no, name: `의약품개요정보(e약은요): 가상정${no}` });
const PERMIT_SOURCE: Source = { drug_id: 1201, name: "의약품 제품 허가정보: 가상정1" };

/**
 * item_id는 d{약 순서}-c/s/h{번호} (app/services/medication_guide.py build_content)
 * 걸린 항목은 주의할 점(c)이면 공공데이터 원문, 병원에 가야 할 증상(h)이면 고정 문구로 바뀝니다(apply_fallbacks).
 */
function textItems(no: number, kind: "c" | "h", texts: string[], fallbackIds: string[] = []): TextItem[] {
  const replaced = kind === "c" ? FALLBACK_SOURCE_TEXT : FALLBACK_FIXED_TEXT;
  const items = texts.map((text, i): TextItem => {
    const item_id = `d${no}-${kind}${i + 1}`;
    const fallback = fallbackIds.includes(item_id);
    return { item_id, text: fallback ? replaced : text, sources: [eDrugSource(no)], check: fallback ? "fallback" : "verified" };
  });
  const firstFallback = items.findIndex((item) => item.check === "fallback");
  return items.filter((item, i) => item.check !== "fallback" || i === firstFallback);
}

/** 걸린 부작용은 증상이 공공데이터 원문, 대처가 고정 문구로 바뀝니다(apply_fallbacks). 처음 걸린 항목만 남깁니다. */
function sideEffects(
  no: number,
  rows: [symptom: string, what_to_do: string][],
  fallbackIds: string[] = [],
): MedicationDrug["side_effects"] {
  const items = rows.map(([symptom, what_to_do], i): MedicationDrug["side_effects"][number] => {
    const item_id = `d${no}-s${i + 1}`;
    const fallback = fallbackIds.includes(item_id);
    return {
      item_id,
      symptom: fallback ? FALLBACK_SOURCE_TEXT : symptom,
      what_to_do: fallback ? FALLBACK_WHAT_TO_DO : what_to_do,
      sources: [eDrugSource(no)],
      check: fallback ? "fallback" : "verified",
    };
  });
  const firstFallback = items.findIndex((item) => item.check === "fallback");
  return items.filter((item, i) => item.check !== "fallback" || i === firstFallback);
}

const tablet = (time: string, meal: string) => ({
  dose_per_time: { text: "1정", min: 1, max: 1, unit: "정", parsed: true },
  times_per_day: 1,
  total_days: 30,
  as_needed: false,
  dose_times: [time],
  skipped_meals: [],
  unconfirmed_dose_nos: [],
  easy_text: `하루 한 번, ${meal} 식사 후 30분에 1정씩 드세요.`,
});

// D-1 목록과 D-2 화면을 잇는 가짜 처방 번호
const MOCK_COMPLETED_ID = 123;
const MOCK_IN_PROGRESS_ID = 124;
const MOCK_FAILED_ID = 125;

const GUIDE_COMPLETED: GuideResponse = {
  prescription_id: MOCK_COMPLETED_ID,
  is_outdated: false,
  used_default_profile: true,
  disclaimer: DISCLAIMER,
  medication: {
    guide_id: 9001,
    status: "completed_with_replacements",
    created_at: "2026-11-20T09:01:10+09:00",
    regen_left: 3,
    content: {
      drugs: [
        {
          prescription_item_id: 501,
          drug_name: "가상정1",
          has_public_data: true,
          // 점심을 먹지 않는 일과: 점심 회차는 시각 없이 끼니 안내 (test_how_to_take_skipped_meals)
          how_to_take: {
            ...tablet("08:30", "아침"),
            times_per_day: 2,
            skipped_meals: ["lunch"],
            easy_text: "하루 두 번, 아침과 점심 식사 후 30분에 1정씩 드세요.",
          },
          cautions: textItems(
            1,
            "c",
            [
              "임신한 분이나 임신했을 가능성이 있는 분, 수유 중인 분은 이 약을 드시면 안 되니 드시기 전에 의사·약사에게 꼭 알려 주세요.",
              "임신이 확인되면 바로 의사·약사와 상의해 주세요. 이 약은 임신 중에는 사용할 수 없어요.",
              "이 약을 드시면 어지러울 수 있으니 고소작업이나 자동차 운전 같이 위험한 일은 조심해 주세요.",
            ],
            ["d1-c1", "d1-c2"],
          ),
          side_effects: sideEffects(1, [
            ["어지럼증, 두통", KEEP_WHAT_TO_DO],
            ["졸음, 가슴 불편감, 가슴 통증, 부종", KEEP_WHAT_TO_DO],
            ["소화불량, 변비, 메스꺼움", KEEP_WHAT_TO_DO],
          ]),
          see_doctor_if: textItems(
            1,
            "h",
            [
              "얼굴이나 입술이 붓거나 숨쉬기가 어려울 때 바로 병원에 가 주세요.",
              "실신하거나 의식을 잃을 때 바로 병원에 가 주세요.",
            ],
            ["d1-h2"],
          ),
        },
        {
          prescription_item_id: 502,
          drug_name: "가상정2",
          has_public_data: true,
          // 1회차만 끼니를 고른 약: 2회차는 번호로 확인 안내 (test_how_to_take_unconfirmed_dose_nos)
          how_to_take: {
            ...tablet("19:00", "저녁"),
            times_per_day: 2,
            unconfirmed_dose_nos: [2],
            easy_text: "하루 두 번, 식사 후 30분에 1정씩 드세요.",
          },
          cautions: textItems(
            2,
            "c",
            [
              "이 약의 성분에 과민증이 있었던 분, 활동성 간질환이 있는 분, 중증 간장애나 담도폐쇄가 있는 분, 근육병증이 있는 분, 임신했거나 임신 가능성이 있는 분, 수유 중인 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
              "사이클로스포린을 드시고 있는 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
              "다른 약을 드시고 있으면 의사·약사에게 알려 주세요. 특히 피브레이트계 약물이나 니코틴산 계열 약을 드시면 근육 관련 부작용이 생길 수 있어요.",
            ],
            ["d2-c2", "d2-c3"],
          ),
          side_effects: sideEffects(
            2,
            [
              ["근육통, 근육 무력감, 근육 경련", "근육 증상이 있으면 바로 의사·약사에게 알려 주세요."],
              ["복통, 소화불량, 구역, 설사, 변비", KEEP_WHAT_TO_DO],
              ["두통, 어지러움, 불면", KEEP_WHAT_TO_DO],
            ],
            ["d2-s1"],
          ),
          see_doctor_if: textItems(2, "h", [
            "근육통이나 근육 무력감이 심하고 소변 색이 진하게 변할 때 바로 병원에 가 주세요.",
            "피부가 노랗게 변하거나 발진, 가려움, 두드러기, 부종이 생길 때 병원에 가 주세요.",
          ]),
        },
        {
          prescription_item_id: 503,
          drug_name: "가상연고",
          has_public_data: false,
          how_to_take: {
            dose_per_time: { text: "적당량", min: null, max: null, unit: null, parsed: false },
            times_per_day: 2,
            total_days: 7,
            as_needed: false,
            dose_times: [],
            skipped_meals: [],
            unconfirmed_dose_nos: [1, 2],
            easy_text: "하루 두 번, 적당량을 바르세요. 바르는 시간은 의사·약사에게 확인해 주세요.",
          },
          cautions: [],
          side_effects: [],
          see_doctor_if: [],
        },
        {
          // 필요시 약: 시각이 없어도 '복용 시간 확인 필요'가 아니라 '필요할 때 복용'으로 보임 (test_as_needed_drug_how_to_take)
          prescription_item_id: 504,
          drug_name: "가상진통정",
          has_public_data: false,
          how_to_take: {
            dose_per_time: { text: "1정", min: 1, max: 1, unit: "정", parsed: true },
            times_per_day: 3,
            total_days: 5,
            as_needed: true,
            dose_times: [],
            skipped_meals: [],
            unconfirmed_dose_nos: [],
            easy_text: "필요할 때 1정씩 드세요.",
          },
          cautions: [],
          side_effects: [],
          see_doctor_if: [],
        },
      ],
      sources: [
        { ...eDrugSource(1), data_fetched_at: "2026-11-24" },
        { ...eDrugSource(2), data_fetched_at: "2026-11-24" },
      ],
    },
  },
  lifestyle: {
    guide_id: 9002,
    status: "completed_with_replacements", // l2·l3은 검증에서 빠짐 (test_verify_guide.py)
    created_at: "2026-11-20T09:01:10+09:00",
    content: {
      rules_version: "lifestyle_rules_v2",
      topics: ["음주", "65세 이상", "공통"], // l2·l3이 빠져도 l5가 남아 65세 이상 주제가 보임
      items: [
        {
          item_id: "l1",
          topic: "음주",
          prescription_item_id: 501,
          drug_id: 1201,
          drug_name: "가상정1",
          text: "술을 많이 드시는 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
          my_situation: "술을 드신다고 입력하셔서 알려 드려요.",
          source_text: ["1) 이 약을 복용하는 동안 음주를 피할 것."],
          is_contraindication: false,
          sources: [PERMIT_SOURCE],
          check: null,
        },
        {
          item_id: "l5", // 검증에 걸린 금기 카드 (lifestyle 검증: 빼지 않고 고정 문장으로 바꿈)
          topic: "65세 이상",
          prescription_item_id: 502,
          drug_id: 1202,
          drug_name: "가상정2",
          text: "이 약은 65세 이상 관련 주의가 필요해요. 의사·약사에게 꼭 알려 주세요",
          my_situation: null,
          source_text: ["1) 가상 '투여하지 말 것' 원문 줄이에요. 실제로는 공공데이터 원문이 들어가요."],
          is_contraindication: true,
          sources: [eDrugSource(2)],
          check: "fallback",
        },
        {
          item_id: "l4",
          topic: "공통",
          prescription_item_id: 501,
          drug_id: 1201,
          drug_name: "가상정1",
          text: "이 약을 드시면 어지러움이 생길 수 있으니 높은 곳에서 일하거나 자동차를 운전하는 등 위험한 기계를 다루는 일은 조심해 주세요. 자몽이나 자몽주스는 이 약과 함께 드시지 않는 것이 좋아요.",
          my_situation: null,
          source_text: ["3) 자몽주스와 함께 투여 시 혈중 농도가 증가하였다."],
          is_contraindication: false,
          sources: [PERMIT_SOURCE],
          check: null,
        },
      ],
      sources: [
        { ...PERMIT_SOURCE, data_fetched_at: "2026-11-24" },
        { ...eDrugSource(2), data_fetched_at: "2026-11-24" },
      ],
    },
  },
};

// 백엔드 GUIDE_IN_PROGRESS
const GUIDE_IN_PROGRESS: GuideResponse = {
  prescription_id: MOCK_IN_PROGRESS_ID,
  is_outdated: false,
  used_default_profile: false,
  disclaimer: DISCLAIMER,
  medication: { guide_id: 9001, status: "verifying" },
  lifestyle: { guide_id: 9002, status: "generating" },
};

// 백엔드 GUIDE_FAILED
const GUIDE_FAILED: GuideResponse = {
  prescription_id: MOCK_FAILED_ID,
  is_outdated: false,
  used_default_profile: false,
  disclaimer: DISCLAIMER,
  medication: {
    guide_id: 9001,
    status: "failed",
    fallback: {
      drugs: [
        {
          prescription_item_id: 502,
          drug_name: "가상캡슐",
          efficacy: "가상 효능이에요.",
          usage_text: "가상 용법이에요.",
          precautions: "가상 주의사항이에요. ".repeat(12).trim(), // 실제 원문처럼 길어서 접히는 경우
          data_fetched_at: "2026-11-24",
        },
      ],
    },
  },
  lifestyle: { guide_id: 9002, status: "failed" },
};

const GUIDE_LIST: GuideListResponse = {
  items: [
    {
      prescription_id: MOCK_COMPLETED_ID,
      hospital_name: "가상내과의원",
      prescribed_date: "2026-11-20",
      drug_count: 4,
      status: "completed_with_replacements",
      is_outdated: false,
      created_at: "2026-11-20T09:01:10+09:00",
    },
    {
      prescription_id: MOCK_IN_PROGRESS_ID,
      hospital_name: "가상정형외과",
      prescribed_date: null,
      drug_count: 1,
      status: "generating",
      is_outdated: false,
      created_at: "2026-12-02T10:15:00+09:00",
    },
    {
      prescription_id: MOCK_FAILED_ID,
      hospital_name: "가상가정의학과",
      prescribed_date: "2026-11-28",
      drug_count: 2,
      status: "failed",
      is_outdated: false,
      created_at: "2026-11-28T14:20:00+09:00",
    },
  ],
  page: 1,
  size: 100,
  total: 3,
};

export function mockGetGuides(page = 1): Promise<GuideListResponse> {
  const { items, size, total } = GUIDE_LIST;
  const rows = structuredClone(items.slice((page - 1) * size, page * size));
  for (const row of rows) {
    if (mockRegenPending.has(row.prescription_id)) row.status = GUIDE_IN_PROGRESS.medication.status;
  }
  return Promise.resolve({ page, size, total, items: rows });
}

// D-1 가짜 목록과 맞춥니다: 만드는 중·실패 번호만 따로, 나머지는 완성
export function mockGetPrescriptionGuides(id: number): Promise<GuideResponse> {
  if (mockRegenPending.has(id)) return Promise.resolve({ ...structuredClone(GUIDE_IN_PROGRESS), prescription_id: id });
  const guide = [GUIDE_IN_PROGRESS, GUIDE_FAILED].find((g) => g.prescription_id === id) ?? GUIDE_COMPLETED;
  const body = { ...structuredClone(guide), prescription_id: id };
  if ("regen_left" in body.medication) body.medication.regen_left = mockRegenLeft.get(id) ?? 3;
  return Promise.resolve(body);
}

// 백엔드 7-2-1 다시 만들기: 처방마다 하루 3회, 넘으면 429 RATE_LIMITED (새로고침하면 다시 3회)
const mockRegenLeft = new Map<number, number>();
const mockRegenPending = new Set<number>();

// 상세에서 바로 목록으로 돌아가도 다음 조회 주기까지 같은 진행 상태를 보여 준다.
function startMockGeneration(id: number) {
  mockRegenPending.add(id);
  window.setTimeout(() => mockRegenPending.delete(id), 2000);
}

export function mockRegenerateGuides(id: number): Promise<GuideRetryResponse> {
  const left = mockRegenLeft.get(id) ?? 3;
  if (left === 0) {
    return Promise.reject(new ApiError(429, { code: "RATE_LIMITED", message: "오늘은 더 이상 다시 만들 수 없어요" }));
  }
  mockRegenLeft.set(id, left - 1);
  startMockGeneration(id);
  return Promise.resolve({
    prescription_id: id,
    medication: { guide_id: 9001, status: "generating" },
    lifestyle: { guide_id: 9002, status: "generating" },
  });
}

// 실패 예시는 두 탭 모두 실패했으므로 재시도 직후 두 탭의 진행 상태를 보여 준다.
export function mockRetryGuides(id: number): Promise<GuideRetryResponse> {
  startMockGeneration(id);
  return Promise.resolve({
    prescription_id: id,
    medication: { guide_id: 9001, status: "generating" },
    lifestyle: { guide_id: 9002, status: "generating" },
  });
}
