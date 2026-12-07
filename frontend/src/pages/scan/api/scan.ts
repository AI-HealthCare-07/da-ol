import { api, getAccessToken, refreshAccessToken } from "@/shared/api/client";

// 명세 6장 처방 등록(AI A, 채민). B-1 업로드·읽는 중, B-2 인식 결과 확인에서만 씁니다.

export type DocType = "prescription" | "pill_envelope";
export type ScanMeal = "breakfast" | "lunch" | "dinner";
// 인식 단계에서는 1차가 받지 않는 값(between_meals 등)도 올 수 있어요. 확정 때는 ALLOWED_TIMINGS만 보냅니다.
export type ScanTiming = "after_meal" | "before_meal" | "bedtime" | "between_meals" | "empty_stomach" | "interval";
export const ALLOWED_TIMINGS = ["after_meal", "before_meal", "bedtime"] as const;

export interface FieldValue<T> {
  value: T;
  confidence: number | null;
  needs_check: boolean;
}

export interface DosePerTime {
  text: string;
  min: number | null;
  max: number | null;
  unit: string | null;
  parsed: boolean;
}

export interface ScanDose {
  dose_no: number;
  meal: ScanMeal | null;
  timing: ScanTiming | null;
  offset_min: number | null;
}

export interface ScanDrug {
  line_no: number;
  page_no: number | null;
  raw_text: string | null;
  drug_name: FieldValue<string>;
  match: {
    status: "exact" | "candidates" | "none";
    drug_id: number | null;
    candidates: { drug_id: number; item_name: string; company: string | null; similarity: number }[];
  };
  is_oral: boolean | null;
  dose_per_time: DosePerTime & { confidence: number | null; needs_check: boolean; edited?: boolean };
  times_per_day: FieldValue<number | null>;
  total_days: FieldValue<number | null>;
  instruction_text: string | null;
  dosage: {
    parsed_by: "rule" | "user";
    needs_confirm: boolean;
    as_needed: boolean;
    doses: ScanDose[];
    cycle: { type: string; start_date: string };
  };
}

export interface PossiblyMissing {
  page_no: number;
  raw_text: string;
  drug_name: string;
  drug_id: number;
  item_name: string;
}

interface ScanBase {
  scan_id: number;
  doc_type?: DocType;
  image_delete_due_at?: string;
}

export type ScanStatus =
  | (ScanBase & { status: "uploaded"; step: "reading" | "structuring" })
  | (ScanBase & {
      status: "ocr_done";
      pages: { page_no: number }[];
      edited: boolean;
      hospital_name: FieldValue<string | null>;
      prescribed_date: FieldValue<string | null>;
      drugs: ScanDrug[];
      possibly_missing: PossiblyMissing[];
    })
  | (ScanBase & { status: "ocr_failed"; fail_reason: string; message: string })
  | (ScanBase & { status: "confirmed"; prescription_id: number })
  | (ScanBase & { status: "expired" });

export type ScanDone = Extract<ScanStatus, { status: "ocr_done" }>;

export interface ConfirmDrug {
  line_no: number | null;
  drug_id: number | null;
  drug_name: string;
  raw_text: string | null;
  dose_per_time: DosePerTime;
  times_per_day: number | null;
  total_days: number;
  instruction_text: string | null;
  dosage: {
    parsed_by: "rule" | "user";
    as_needed: boolean;
    doses: { dose_no: number; meal: ScanMeal | null; timing: (typeof ALLOWED_TIMINGS)[number] | null; offset_min: number | null }[];
    cycle: { type: "daily"; start_date: string };
  };
}

export interface ConfirmBody {
  hospital_name: string | null;
  prescribed_date: string | null;
  drugs: ConfirmDrug[];
}

export interface ConfirmResult {
  scan_id: number;
  status: "confirmed";
  prescription_id: number;
  conditions_to_confirm: { condition_id: number; prescription_item_id: number; drug_name: string; dose_no: number; reason: "meal_unknown" | "timing_unknown" }[];
}

/** [POST] /scans: 올린 순서대로 페이지 번호가 매겨집니다 */
export function createScan(files: File[], docType: DocType) {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));
  form.append("doc_type", docType);
  return api<{ scan_id: number; status: "uploaded"; step: "reading"; doc_type: DocType; page_count: number; image_delete_due_at: string }>(
    "/scans",
    { method: "POST", body: form },
  );
}

export const getScan = (scanId: number, signal?: AbortSignal) => api<ScanStatus>(`/scans/${scanId}`, { signal });

/** 문서 종류 다시 고르기(202). OCR은 다시 하지 않고 정리만 다시 해요 */
export const changeDocType = (scanId: number, docType: DocType) =>
  api<{ scan_id: number; status: "uploaded"; step: "structuring" }>(`/scans/${scanId}`, { method: "PATCH", body: { doc_type: docType } });

export const confirmScan = (scanId: number, body: ConfirmBody) =>
  api<ConfirmResult>(`/scans/${scanId}/confirm`, { method: "POST", body });

/** 고친 값 저장(PATCH ①). 새 줄은 line_no 없이 보내고, 응답은 고친 값이 반영된 ocr_done 모양(edited: true) */
export const editScanDrugs = (scanId: number, drugs: { drug_name: string; drug_id: number | null }[]) =>
  api<ScanDone>(`/scans/${scanId}`, { method: "PATCH", body: { drugs } });

/** 읽기 취소(원본 삭제) */
export const deleteScan = (scanId: number) => api<void>(`/scans/${scanId}`, { method: "DELETE" });

/**
 * 원본 페이지 이미지. 인증 헤더가 필요해서 <img src>로 바로 못 쓰고 blob URL로 만듭니다(명세 6장).
 * client.ts의 api()는 JSON만 돌려주므로 여기서 fetch를 직접 쓰되, 401이면 재발급 한 번은 같게 합니다.
 */
export async function fetchPageImage(scanId: number, pageNo: number, signal?: AbortSignal): Promise<string> {
  const get = () =>
    fetch(`/api/v1/scans/${scanId}/pages/${pageNo}/image`, {
      headers: getAccessToken() ? { Authorization: `Bearer ${getAccessToken()}` } : {},
      signal,
    });
  let res = await get();
  if (res.status === 401) {
    await refreshAccessToken();
    res = await get();
  }
  if (!res.ok) throw new Error(String(res.status));
  return URL.createObjectURL(await res.blob());
}
