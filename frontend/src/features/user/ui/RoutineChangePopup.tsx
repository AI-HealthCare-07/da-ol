import { useState } from "react";
import type { RoutineChange } from "@/shared/api/dailyRoutines";

// 일과 변경 전후 팝업 (REQ-MED-011, 명세 4-10 POST /users/me/daily-routines/preview)
// 바뀌는 회차만 보여 주고 [적용]하면 PUT. 직접 조정한 회차는 '조정 유지 / 새 계산'을 회원이 고릅니다.

const DAY: Record<RoutineChange["day_type"], string> = { weekday: "평일", weekend: "주말" };

/** 새 계산을 골랐을 때 use_calculated에 넣을 id.
 *  주말 일과를 처음 넣으면 주말 행이 아직 없어 schedule_id가 null → 같은 회차 평일 행의 id를 넣으면 주말 행도 새 계산을 씀(명세 4-10). */
function choiceId(c: RoutineChange, all: RoutineChange[]): number | null {
  if (c.schedule_id !== null) return c.schedule_id;
  const weekdayRow = all.find(
    (o) => o.day_type === "weekday" && o.prescription_item_id === c.prescription_item_id && o.dose_no === c.dose_no,
  );
  return weekdayRow?.schedule_id ?? null;
}

const rowKey = (c: RoutineChange) => `${c.prescription_item_id}-${c.dose_no}-${c.day_type}`;

interface Props {
  changes: RoutineChange[];
  saving: boolean;
  onApply: (useCalculated: number[]) => void;
  onCancel: () => void;
}

export default function RoutineChangePopup({ changes, saving, onApply, onCancel }: Props) {
  // 새 계산을 고른 회차(rowKey). 기본은 직접 조정한 시각 유지
  const [useNew, setUseNew] = useState<Set<string>>(new Set());

  const apply = () => {
    const ids = changes
      .filter((c) => useNew.has(rowKey(c)))
      .map((c) => choiceId(c, changes))
      .filter((id): id is number => id !== null);
    onApply([...new Set(ids)]);
  };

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
            const key = rowKey(c);
            const needsCheck = c.after_status === "needs_check";
            const canChoose = c.adjusted_time !== null && !needsCheck && choiceId(c, changes) !== null;
            return (
              <li key={key} className="rounded-xl bg-cream px-4 py-4">
                <p className="font-bold">{c.drug_name}</p>
                <p className="text-[15px] text-ink-sub">
                  {c.dose_no}회차 · {DAY[c.day_type]}
                </p>
                {canChoose ? (
                  <div className="mt-2 grid grid-cols-2 gap-2" role="radiogroup" aria-label={`${c.drug_name} ${c.dose_no}회차 시각`}>
                    {[
                      { on: !useNew.has(key), caption: "직접 정한 시각 유지", time: c.adjusted_time, next: false },
                      { on: useNew.has(key), caption: "새로 계산한 시각", time: c.after_time, next: true },
                    ].map((o) => (
                      <button
                        key={o.caption}
                        type="button"
                        role="radio"
                        aria-checked={o.on}
                        aria-label={`${o.caption} ${o.time}`}
                        className={`tap rounded-xl border-[1.5px] px-2 py-2 break-keep ${o.on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`}
                        onClick={() =>
                          setUseNew((prev) => {
                            const next = new Set(prev);
                            if (o.next) next.add(key);
                            else next.delete(key);
                            return next;
                          })
                        }
                      >
                        <span className="block text-[15px]">{o.caption}</span>
                        <span className="block text-lg">{o.time}</span>
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1 text-lg">
                    {c.before_time ?? "시각 확인 필요"} → <b>{needsCheck ? "시각 확인 필요" : c.after_time}</b>
                  </p>
                )}
                {needsCheck && (
                  <p className="mt-1 text-[15px] text-sun-ink">
                    {c.reason === "meal_skipped" ? "드시지 않는 끼니라 복용 시간을 정하지 못해요. " : ""}
                    약사·의사에게 복용 시간을 확인해 주세요
                  </p>
                )}
              </li>
            );
          })}
        </ul>

        <div className="mt-5 grid grid-cols-2 gap-2">
          <button
            type="button"
            className="tap rounded-xl border-[1.5px] border-line bg-white text-lg font-bold"
            onClick={onCancel}
            disabled={saving}
          >
            취소
          </button>
          <button type="button" className="tap rounded-xl bg-leaf text-lg font-bold text-white" onClick={apply} disabled={saving}>
            {saving ? "저장하는 중…" : "적용"}
          </button>
        </div>
      </div>
    </div>
  );
}
