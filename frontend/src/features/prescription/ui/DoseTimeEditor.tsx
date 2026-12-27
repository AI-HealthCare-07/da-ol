import { useId, useState } from "react";
import TimeField from "@/shared/ui/TimeField";
import { isClockTime } from "@/shared/lib/clockTime";
import { ApiError } from "@/shared/api/client";
import { type DoseScheduleAdjusted, type DoseScheduleWarning, updateDoseSchedule } from "@/shared/api/prescriptions";

// 복용 시각 직접 조정 (REQ-MED-010, 명세 4-10 PATCH /dose-schedules, 와이어프레임 C-2 '시각 수정 화면')
// C-2 약 상세(회차 여러 개)와 A-2 홈(회차 하나)이 같은 화면을 씁니다.
// - 맨 위 약사 상의 문구는 늘 보입니다(12/7 약사 확인).
// - 경고가 있어도 서버는 저장합니다. 화면은 사실만 알리고, 바꾸라·되돌리라고 권하지 않습니다(AGENTS.md 7장).
// - 저장할 때마다 onSaved로 알려 화면이 다시 불러오게 합니다(시각·직접 조정 표시가 서버 값으로 바뀜).

export const PHARMACIST_NOTICE = "복용 시간을 자주 바꾸기 전에 약사와 상의하세요";

// 경고 문구는 프론트가 가집니다(명세 4-10 warning). 와이어프레임 C-2와 같은 문장
export const WARNING_TEXT: Record<DoseScheduleWarning, string> = {
  after_meal_moved_before: "식후에 드시는 약인데 식사 전 시각이에요",
  before_meal_moved_after: "식전에 드시는 약인데 식사 시각과 같거나 뒤예요",
  order_changed: "같은 약의 앞뒤 회차와 순서가 바뀌었어요",
};

export interface EditableDose {
  scheduleId: number;
  label: string; // 예: "1회차 · 아침 식후 30분"
  time: string; // 지금 쓰는 시각 "08:30"
  isAdjusted: boolean;
}

/** 저장 결과를 화면 문장 몇 줄로 (와이어프레임 C-2). today는 회원 일과 기준 오늘 "YYYY-MM-DD" */
export function resultLines(res: DoseScheduleAdjusted, today: string): string[] {
  const lines: string[] = [];
  if (res.applies_from === null) lines.push("남은 복용이 없어서 바뀌는 날이 없어요");
  else if (res.applies_from === today) lines.push("오늘부터 바뀌어요");
  else {
    const [, m, d] = res.applies_from.split("-").map(Number);
    lines.push(`${m}월 ${d}일부터 바뀌어요`);
  }
  if (res.applies_to.length === 1) lines.push(res.applies_to[0] === "weekday" ? "평일 시간만 바뀌어요" : "주말 시간만 바뀌어요");
  return lines;
}

interface RowState {
  value: string; // 입력 칸 글자 그대로
  saving: boolean;
  error: string;
  result: DoseScheduleAdjusted | null;
}

interface Props {
  doses: EditableDose[];
  today: string; // 적용일 문구의 '오늘'
  onSaved: (res: DoseScheduleAdjusted) => void;
  onClose?: () => void; // 있으면 [닫기] 버튼
}

export default function DoseTimeEditor({ doses, today, onSaved, onClose }: Props) {
  const id = useId();
  const [rows, setRows] = useState<Record<number, RowState>>({});
  const row = (d: EditableDose): RowState => rows[d.scheduleId] ?? { value: d.time, saving: false, error: "", result: null };
  const patch = (id: number, p: Partial<RowState>, base: RowState) => setRows((r) => ({ ...r, [id]: { ...base, ...(r[id] ?? {}), ...p } }));

  const save = async (d: EditableDose, adjusted: string | null) => {
    const base = row(d);
    patch(d.scheduleId, { saving: true, error: "", result: null }, base);
    try {
      const res = await updateDoseSchedule(d.scheduleId, adjusted);
      // 원래 시각으로 되돌리면 입력 칸도 서버가 준 시각으로 맞춤
      patch(d.scheduleId, { saving: false, result: res, value: res.dose_time ?? base.value }, base);
      onSaved(res);
    } catch (e) {
      // 422는 칸 사유(fields.adjusted_time)를 그대로, 그 밖에는 서버 문구
      const msg = e instanceof ApiError ? (e.fields?.adjusted_time ?? e.message) : "저장하지 못했어요. 다시 시도해 주세요";
      patch(d.scheduleId, { saving: false, error: msg }, base);
    }
  };

  return (
    <div className="rounded-xl bg-cream p-4 text-base break-keep [overflow-wrap:anywhere]">
      <p className="text-balance font-bold text-sun-ink">{PHARMACIST_NOTICE}</p>
      <ul className="mt-4 space-y-4">
        {doses.map((d) => {
          const r = row(d);
          const valid = isClockTime(r.value);
          const changed = valid && r.value !== d.time;
          const error = r.error || (!valid && r.value.length >= 5 ? "00:00부터 23:59까지 입력해 주세요." : "");
          const errorId = error ? `${id}-${d.scheduleId}` : undefined;
          return (
            <li key={d.scheduleId} className="@container">
              <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-medium">
                {d.label}
                {d.isAdjusted && <span className="rounded-lg bg-leaf-soft px-2 py-1 whitespace-nowrap text-olive-ink">직접 바꾼 시각</span>}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <TimeField
                  className="w-36 flex-auto @min-[24em]:w-48 @min-[24em]:flex-none"
                  label={`${d.label} 복용 시각`}
                  value={r.value}
                  disabled={r.saving}
                  errorId={errorId}
                  onChange={(value) => patch(d.scheduleId, { value, error: "", result: null }, r)}
                />
                <button type="button" className="tap shrink-0 rounded-xl olive-action px-4 font-bold" disabled={!changed || r.saving} onClick={() => void save(d, r.value)}>
                  저장
                </button>
                {d.isAdjusted && (
                  <button type="button" className="tap grow rounded-xl border-[1.5px] border-line bg-white px-4 @min-[24em]:grow-0" disabled={r.saving} onClick={() => void save(d, null)}>
                    원래 시각으로
                  </button>
                )}
              </div>
              {error && <p id={errorId} role="alert" className="mt-2 text-error">{error}</p>}
              {r.result && (
                <div className="mt-2 space-y-2">
                  {resultLines(r.result, today).map((line) => (
                    <p key={line} className="text-ink-sub">{line}</p>
                  ))}
                  {r.result.warning && <p className="text-sun-ink">{WARNING_TEXT[r.result.warning]}</p>}
                  {r.result.visit_question_added && <p className="text-ink-sub">다음 진료 때 물어볼 질문에 넣어 두었어요</p>}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {onClose && (
        <button type="button" className="tap mt-4 w-full rounded-xl border-[1.5px] border-line bg-white font-bold" onClick={onClose}>
          닫기
        </button>
      )}
    </div>
  );
}
