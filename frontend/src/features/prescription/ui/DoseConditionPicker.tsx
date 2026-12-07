import { useState } from "react";
import { ApiError } from "@/shared/api/client";
import {
  type DoseConditionUpdate,
  type DoseConditionUpdated,
  type DoseTiming,
  type Meal,
  updateDoseCondition,
} from "@/shared/api/prescriptions";

// '복용 조건 확인 필요' 회차 하나를 고르는 칩 (명세 6장 PATCH /dose-conditions, 와이어프레임 A-2·B-2·C-2)
// - meal_unknown(끼니만 모름): [아침] [점심] [저녁]. 누르면 바로 끼니만 저장
// - timing_unknown(복용법 자체를 모름): 식전·식후·취침 전 + 끼니 + 분. 다 고르면 저장
// 저장 뒤 할 일(홈·약 상세 다시 불러오기, 홈으로 이동)은 화면마다 달라서 onSaved로 넘깁니다.
// 칩 모양은 직접 입력(B-1-3)·B-2와 같습니다.

const MEALS: { value: Meal; label: string }[] = [
  { value: "breakfast", label: "아침" },
  { value: "lunch", label: "점심" },
  { value: "dinner", label: "저녁" },
];
const TIMINGS: { value: DoseTiming; label: string }[] = [
  { value: "before_meal", label: "식전" },
  { value: "after_meal", label: "식후" },
  { value: "bedtime", label: "취침 전" },
];

const chip = (on: boolean) =>
  `tap rounded-xl border-[1.5px] px-3 ${on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`;

export interface Draft {
  timing: DoseTiming | null;
  meal: Meal | null;
  offset: string; // 입력 칸 글자 그대로 (식전·식후 n분)
}

/**
 * timing_unknown 회차: 지금 고른 값으로 보낼 본문을 만듭니다. 아직 다 고르지 않았으면 null(저장하지 않음).
 * 서버 규칙(명세 6장): 취침 전이면 meal·offset_min을 보내면 422, 식전·식후는 meal이 있어야 확인 끝, offset_min은 0~120.
 */
export function toRequest(d: Draft): DoseConditionUpdate | null {
  if (!d.timing) return null;
  if (d.timing === "bedtime") return { timing: "bedtime" };
  if (!d.meal) return null;
  const offset = d.offset === "" ? "30" : d.offset;
  if (!/^\d+$/.test(offset) || Number(offset) > 120) return null;
  return { timing: d.timing, meal: d.meal, offset_min: Number(offset) };
}

interface Props {
  conditionId: number;
  reason: string; // "meal_unknown" | "timing_unknown"
  label?: string; // 칩 위에 보일 이름 (예: "1회차"). 없으면 줄을 그리지 않음
  onSaved: (res: DoseConditionUpdated) => void;
}

export default function DoseConditionPicker({ conditionId, reason, label, onSaved }: Props) {
  const mealOnly = reason === "meal_unknown";
  const [draft, setDraft] = useState<Draft>({ timing: null, meal: null, offset: "30" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const save = async (body: DoseConditionUpdate) => {
    setSaving(true);
    setError("");
    try {
      onSaved(await updateDoseCondition(conditionId, body));
    } catch (e) {
      // 422는 칸별 사유(fields)를, 그 밖에는 서버 문구를 그대로 보여 줌
      setError(e instanceof ApiError ? (e.fields ? Object.values(e.fields).join(" / ") : e.message) : "저장하지 못했어요. 다시 골라 주세요");
    } finally {
      setSaving(false);
    }
  };

  // timing_unknown: 칸을 바꿀 때마다 다 골랐는지 보고, 다 골랐으면 저장
  const change = (patch: Partial<Draft>) => {
    const next = { ...draft, ...patch };
    setDraft(next);
    const body = toRequest(next);
    if (body) void save(body);
  };

  return (
    <div>
      {label && <p className="mb-2 text-[15px] text-ink-sub">{label}</p>}
      {mealOnly ? (
        <div className="flex flex-wrap gap-2">
          {MEALS.map((m) => (
            <button key={m.value} type="button" className={chip(draft.meal === m.value)} aria-pressed={draft.meal === m.value} disabled={saving} onClick={() => {
              setDraft({ ...draft, meal: m.value });
              void save({ meal: m.value });
            }}>
              {m.label}
            </button>
          ))}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            {TIMINGS.map((t) => (
              <button key={t.value} type="button" className={chip(draft.timing === t.value)} aria-pressed={draft.timing === t.value} disabled={saving} onClick={() => change({ timing: t.value })}>
                {t.label}
              </button>
            ))}
          </div>
          {draft.timing && draft.timing !== "bedtime" && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {MEALS.map((m) => (
                <button key={m.value} type="button" className={chip(draft.meal === m.value)} aria-pressed={draft.meal === m.value} disabled={saving} onClick={() => change({ meal: m.value })}>
                  {m.label}
                </button>
              ))}
              <input
                className="tap w-20 flex-none rounded-xl border-[1.5px] border-line bg-white px-3 text-center text-lg outline-none focus:border-leaf"
                inputMode="numeric"
                value={draft.offset}
                disabled={saving}
                onChange={(e) => setDraft({ ...draft, offset: e.target.value.trim() })}
                onBlur={() => change({})} // 분을 고친 뒤 칸을 떠나면 다시 확인
                aria-label={`${label ?? ""} 몇 분`}
              />
              <span>분</span>
            </div>
          )}
        </>
      )}
      {error && <p className="mt-1.5 text-[15px] text-[#c0502a]">{error}</p>}
    </div>
  );
}
