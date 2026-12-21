import { useState } from "react";
import type { RoutineChange } from "@/shared/api/dailyRoutines";

// 일과 변경 전후 팝업 (REQ-MED-011, 명세 4-10 POST /users/me/daily-routines/preview)
// 바뀌는 회차만 보여 주고 [적용]하면 PUT. 직접 조정한 회차는 '조정 유지 / 새 계산'을 회원이 고릅니다.
// 화살표 뒤 시각은 실제로 저장될 시각과 같아야 합니다(서버 routine_schedule.plan_rows()와 같은 규칙).

const DAY: Record<RoutineChange["day_type"], string> = { weekday: "평일", weekend: "주말" };

/** 이 회차가 평일 행의 조정값을 따르는지.
 *  새 주말 행(주말 일과를 처음 넣어 schedule_id null)과 지워질 주말 행(주말 일과를 끔)은 서버가 평일 행의 조정값을 그대로 씀 */
const followsWeekday = (c: RoutineChange, weekendRemoved: boolean) =>
  c.day_type === "weekend" && (c.schedule_id === null || weekendRemoved);

/** 이 회차의 '조정 유지 / 새 계산'을 정하는 use_calculated id. 모르면 null(고를 수 없음)
 *  - 평일 행을 따르는 주말 회차는 같은 회차 평일 행 id. 평일 행이 바뀌지 않아 changes에 없으면 알 수 없음
 *  - 지워질 주말 행 자기 id는 서버가 무시하므로 쓰지 않음 */
function choiceId(c: RoutineChange, all: RoutineChange[], weekendRemoved: boolean): number | null {
  if (!followsWeekday(c, weekendRemoved)) return c.schedule_id;
  const weekdayRow = all.find(
    (o) => o.day_type === "weekday" && o.prescription_item_id === c.prescription_item_id && o.dose_no === c.dose_no,
  );
  return weekdayRow?.schedule_id ?? null;
}

const rowKey = (c: RoutineChange) => `${c.prescription_item_id}-${c.dose_no}-${c.day_type}`;

interface Props {
  changes: RoutineChange[];
  weekendRemoved: boolean; // 저장할 일과의 weekend가 null(주말 일과를 끔)
  saving: boolean;
  onApply: (useCalculated: number[]) => void;
  onCancel: () => void;
}

export default function RoutineChangePopup({ changes, weekendRemoved, saving, onApply, onCancel }: Props) {
  // 새 계산을 고른 use_calculated id. 같은 id를 쓰는 평일 행·주말 행은 같이 바뀜. 기본은 직접 조정한 시각 유지
  const [useNew, setUseNew] = useState<Set<number>>(new Set());

  const choose = (id: number, next: boolean) =>
    setUseNew((prev) => {
      const s = new Set(prev);
      if (next) s.add(id);
      else s.delete(id);
      return s;
    });

  return (
    <div
      className="fixed inset-0 z-20 flex items-end justify-center bg-black/30 sm:items-center"
      onClick={() => !saving && onCancel()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="복용 시각 변경 확인"
        className="w-full max-w-[480px] rounded-t-3xl bg-white p-6 sm:rounded-3xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="text-xl font-bold">복용 시각이 이렇게 바뀌어요</h2>
        <p className="mt-2 text-ink-sub">오늘 아직 지나지 않은 회차는 오늘부터, 이미 지난 회차는 내일부터 바뀌어요.</p>

        <ul className="mt-4 max-h-[55vh] space-y-2 overflow-y-auto">
          {changes.map((c) => {
            const needsCheck = c.after_status === "needs_check";
            const adjusted = c.adjusted_time !== null && !needsCheck;
            const id = choiceId(c, changes, weekendRemoved);
            const useCalc = id !== null && useNew.has(id);
            const linked = followsWeekday(c, weekendRemoved);
            // 고를 수 없으면 서버가 조정값을 남기므로 조정 시각이 실제로 저장될 시각
            const after = needsCheck ? "시각 확인 필요" : adjusted && !useCalc ? c.adjusted_time : c.after_time;
            return (
              <li key={rowKey(c)} className="rounded-xl bg-cream px-4 py-4">
                <p className="font-bold">{c.drug_name}</p>
                <p className="text-[15px] text-ink-sub">
                  {c.dose_no}회차 · {DAY[c.day_type]}
                </p>
                {adjusted && id !== null ? (
                  <div
                    className="mt-2 grid grid-cols-2 gap-2"
                    role="radiogroup"
                    aria-label={`${c.drug_name} ${c.dose_no}회차 ${DAY[c.day_type]} 시각`}
                  >
                    {[
                      { on: !useCalc, caption: "직접 정한 시각 유지", time: c.adjusted_time, next: false },
                      { on: useCalc, caption: "새로 계산한 시각", time: c.after_time, next: true },
                    ].map((o) => (
                      <button
                        key={o.caption}
                        type="button"
                        role="radio"
                        aria-checked={o.on}
                        aria-label={`${o.caption} ${o.time}`}
                        className={`tap rounded-xl border-[1.5px] px-2 py-2 break-keep ${o.on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`}
                        onClick={() => choose(id, o.next)}
                      >
                        <span className="block text-[15px]">{o.caption}</span>
                        <span className="block text-lg">{o.time}</span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="mt-2 text-lg">
                    {c.before_time ?? "시각 확인 필요"} → <b>{after}</b>
                  </p>
                )}
                {adjusted && linked && id !== null && (
                  <p className="mt-2 text-[15px] text-ink-sub">평일 {c.dose_no}회차와 같이 정해져요</p>
                )}
                {adjusted && id === null && <p className="mt-2 text-[15px] text-ink-sub">직접 정한 시각을 그대로 써요</p>}
                {needsCheck && (
                  <p className="mt-2 text-[15px] text-sun-ink">
                    {c.reason === "meal_skipped" ? "드시지 않는 끼니라 복용 시간을 정하지 못해요. " : ""}
                    약사·의사에게 복용 시간을 확인해 주세요
                  </p>
                )}
              </li>
            );
          })}
        </ul>

        <div className="mt-6 grid grid-cols-2 gap-2">
          <button
            type="button"
            className="tap rounded-xl border-[1.5px] border-line bg-white text-lg font-bold"
            onClick={onCancel}
            disabled={saving}
          >
            취소
          </button>
          <button
            type="button"
            className="tap rounded-xl bg-leaf text-lg font-bold text-white"
            onClick={() => onApply([...useNew])}
            disabled={saving}
          >
            {saving ? "저장하는 중…" : "적용"}
          </button>
        </div>
      </div>
    </div>
  );
}
