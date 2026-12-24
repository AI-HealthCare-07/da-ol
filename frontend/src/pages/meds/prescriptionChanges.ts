import type { PrescriptionDetail, PrescriptionPatch } from "@/shared/api/prescriptions";

type Errors = Record<string, string>;

export function readChanges(detail: PrescriptionDetail, form: FormData) {
  const body: PrescriptionPatch = {};
  const errors: Errors = {};
  const value = (key: string) => String(form.get(key) ?? "").trim();
  for (const key of ["hospital_name", "prescribed_date", "memo"] as const) {
    const next = value(key) || null;
    if (next !== (detail[key]?.trim() || null)) body[key] = next;
  }
  for (const item of detail.items) {
    const id = item.prescription_item_id;
    const text = value(`dose-${id}`);
    const days = value(`days-${id}`);
    const doseChanged = text !== item.dose_per_time.text.trim();
    const daysChanged = !/^\d+$/.test(days) || Number(days) !== item.total_days;
    if (!doseChanged && !daysChanged) continue;
    if (doseChanged && !text) errors[`dose-${id}`] = "1회 용량을 입력해 주세요";
    if (daysChanged && (!/^\d+$/.test(days) || +days < 1 || +days > 365)) {
      errors[`days-${id}`] = "1~365일 사이의 숫자를 입력해 주세요";
    }
    body.items ??= [];
    body.items.push({
      prescription_item_id: id,
      ...(doseChanged && { dose_per_time: { text } }),
      ...(daysChanged && { total_days: Number(days) }),
    });
  }
  return { body, errors };
}

// 서버의 items 순서는 전체 목록이 아니라 실제 전송한 약의 순서입니다.
export function fieldErrors(fields: Errors, patch: PrescriptionPatch) {
  const errors: Errors = {};
  for (const [key, message] of Object.entries(fields)) {
    const match = /^items\[(\d+)\](.*)$/.exec(key);
    const item = match && patch.items?.[Number(match[1])];
    if (item) {
      const field = match[2] === ".total_days" ? "days" : "dose";
      errors[`${field}-${item.prescription_item_id}`] = message;
    } else {
      errors[key] = message;
    }
  }
  return errors;
}
