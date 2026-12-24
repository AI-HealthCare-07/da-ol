import { useState } from "react";
import { ApiError } from "@/shared/api/client";
import {
  DOSE_TIMING_OPTIONS,
  MEAL_OPTIONS,
  type DoseConditionUpdate,
  type DoseConditionUpdated,
  type DoseReason,
  type DoseTiming,
  type Meal,
  updateDoseCondition,
} from "@/shared/api/prescriptions";

// '복용 조건 확인 필요' 회차 하나를 고르는 칩 (명세 6장 PATCH /dose-conditions, 와이어프레임 A-2·B-2·C-2)
// - meal_unknown(끼니만 모름): [아침] [점심] [저녁]. 누르면 바로 끼니만 저장
// - timing_unknown(복용법 자체를 모름): 끼니 + 식전·식후·취침 전 + 분. 다 고른 뒤 [저장]을 눌러야 저장
//   (끼니를 누르는 순간 저장하면 분을 고칠 틈이 없어서 버튼으로 받습니다)
// - meal_skipped(일과에서 그 끼니를 안 먹음, 2차): 골라도 풀리지 않아 칩 없이 안내만 (명세 4-10)
// 저장에 실패하면 고른 칩을 되돌려, 저장된 것처럼 보이지 않게 합니다.
// 저장 뒤 할 일(홈·약 상세 다시 불러오기, 홈으로 이동)은 화면마다 달라서 onSaved로 넘깁니다.
// 칩 모양은 직접 입력(B-1-3)·B-2와 같습니다.

const chip = (on: boolean) =>
  `tap rounded-xl border-[1.5px] px-1 whitespace-nowrap ${on ? "border-olive bg-leaf-soft font-bold text-olive" : "border-line bg-white"}`;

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
  reason: DoseReason;
  label?: string; // 칩 위에 보일 이름 (예: "1회차"). 없으면 줄을 그리지 않음
  skippedMeal?: Meal | null; // meal_skipped 안내에 넣을 끼니 (B-2에서 방금 고른 끼니, 12/16 회의). 없으면 끼니 이름 없이 안내
  onSaved: (res: DoseConditionUpdated) => void;
}

/** meal_skipped 안내 문장. 아침·점심·저녁은 모두 받침이 있어 '을' */
export function mealSkippedText(meal?: Meal | null): string {
  const name = MEAL_OPTIONS.find((m) => m.value === meal)?.label;
  const head = name ? `${name}을 드시지 않는 일과라` : "드시지 않는 끼니라";
  return `${head} 복용 시간을 정하지 못했어요. 약사·의사에게 복용 시간을 확인해 주세요`;
}

export default function DoseConditionPicker({ conditionId, reason, label, skippedMeal, onSaved }: Props) {
  const mealOnly = reason === "meal_unknown";
  const [draft, setDraft] = useState<Draft>({ timing: null, meal: null, offset: "30" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // 저장에 실패하면 onFail로 고른 칩을 되돌립니다.
  const save = async (body: DoseConditionUpdate, onFail?: () => void) => {
    setSaving(true);
    setError("");
    try {
      onSaved(await updateDoseCondition(conditionId, body));
    } catch (e) {
      onFail?.();
      // 422는 칸별 사유(fields)를, 그 밖에는 서버 문구를 그대로 보여 줌
      setError(e instanceof ApiError ? (e.fields ? Object.values(e.fields).join(" / ") : e.message) : "저장하지 못했어요. 다시 골라 주세요");
    } finally {
      setSaving(false);
    }
  };

  // timing_unknown: 다 골랐을 때만 [저장]이 켜집니다.
  const body = mealOnly ? null : toRequest(draft);
  const change = (patch: Partial<Draft>) => {
    setDraft({ ...draft, ...patch });
    setError("");
  };

  if (reason === "meal_skipped") {
    return (
      <div className="text-base break-keep [overflow-wrap:anywhere]">
        {label && <p className="mb-1 text-ink-sub">{label}</p>}
        <p className="text-sun-ink">{mealSkippedText(skippedMeal)}</p>
      </div>
    );
  }

  return (
    <div className="text-base break-keep [overflow-wrap:anywhere]">
      {label && <p className="mb-2 text-ink-sub">{label}</p>}
      {mealOnly ? (
        <div className="grid grid-cols-3 gap-2">
          {MEAL_OPTIONS.map((m) => (
            <button key={m.value} type="button" className={chip(draft.meal === m.value)} aria-pressed={draft.meal === m.value} disabled={saving} onClick={() => {
              const prev = draft;
              setDraft({ ...draft, meal: m.value });
              void save({ meal: m.value }, () => setDraft(prev));
            }}>
              {m.label}
            </button>
          ))}
        </div>
      ) : (
        <>
          {draft.timing !== "bedtime" && (
            <div className="mb-2 grid grid-cols-3 gap-2">
              {MEAL_OPTIONS.map((m) => (
                <button key={m.value} type="button" className={chip(draft.meal === m.value)} aria-pressed={draft.meal === m.value} disabled={saving} onClick={() => change({ meal: m.value })}>
                  {m.label}
                </button>
              ))}
            </div>
          )}
          <div className="grid grid-cols-3 gap-2">
            {DOSE_TIMING_OPTIONS.map((t) => (
              <button key={t.value} type="button" className={chip(draft.timing === t.value)} aria-pressed={draft.timing === t.value} disabled={saving} onClick={() => change({ timing: t.value })}>
                {t.label}
              </button>
            ))}
          </div>
          {draft.timing && draft.timing !== "bedtime" && (
            <div className="mt-2 grid grid-cols-3 items-center gap-2">
              <input
                className="tap w-full min-w-0 rounded-xl border-[1.5px] border-line bg-white px-2 text-center text-lg outline-none focus:border-olive"
                inputMode="numeric"
                value={draft.offset}
                disabled={saving}
                onChange={(e) => change({ offset: e.target.value.trim() })}
                aria-label={`${label ?? ""} 몇 분`}
              />
              <span>분</span>
            </div>
          )}
          {/* 분이 0~120이 아니면 [저장]만 꺼지고 이유가 안 보여서 알려 줌. 문구는 직접 입력과 같음 */}
          {draft.timing && draft.timing !== "bedtime" && draft.offset !== "" && (!/^\d+$/.test(draft.offset) || Number(draft.offset) > 120) && (
            <p className="mt-2 text-error">0~120분으로 입력해 주세요</p>
          )}
          {draft.timing && (
            <button type="button" className="tap mt-2 rounded-xl olive-action px-4 py-2 font-bold" disabled={!body || saving} onClick={() => body && void save(body)}>
              저장
            </button>
          )}
        </>
      )}
      {error && <p className="mt-2 text-error">{error}</p>}
    </div>
  );
}
