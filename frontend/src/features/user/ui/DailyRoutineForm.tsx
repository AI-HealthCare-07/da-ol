import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/shared/api/client";
import {
  getDailyRoutines,
  previewDailyRoutines,
  saveDailyRoutines,
  type DailyRoutines,
  type Routine,
  type RoutineChange,
  type RoutinesInput,
} from "@/shared/api/dailyRoutines";
import RoutineChangePopup from "./RoutineChangePopup";

// E-2 생활 일과 섹션 (REQ-USER-013, 명세 4-10 GET·PUT /users/me/daily-routines)
// 건강 프로필과 API·저장 흐름(변경 전후 팝업)이 달라서 따로 저장합니다.
// 입력 전이면 서버가 기본 일과를 돌려주므로 그 값을 칸에 채우고 안내를 보여 줍니다.

// meal: 끼니 칸이면 [먹지 않음]을 다시 끌 때 넣을 기본 시각(명세 4-10 기본 일과)
const FIELDS: { key: keyof Routine; label: string; meal?: string }[] = [
  { key: "wake_time", label: "기상" },
  { key: "breakfast_time", label: "아침", meal: "08:00" },
  { key: "lunch_time", label: "점심", meal: "12:30" },
  { key: "dinner_time", label: "저녁", meal: "18:30" },
  { key: "sleep_time", label: "취침" },
];

const field = "tap w-full min-w-0 rounded-xl border-[1.5px] border-line bg-white px-3 text-lg outline-none focus:border-leaf";
const chip = (on: boolean) =>
  `tap rounded-xl border-[1.5px] px-3 ${on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`;

function RoutineFields({ title, value, onChange }: { title: string; value: Routine; onChange: (next: Routine) => void }) {
  return (
    <fieldset className="mt-4">
      <legend className="mb-2 font-bold">{title}</legend>
      <div className="grid grid-cols-[3rem_minmax(0,1fr)_auto] items-center gap-2">
        {FIELDS.map(({ key, label, meal }) => {
          const skipped = value[key] === null; // 끼니 null = 먹지 않음 → 그 끼니에 기대는 회차는 '확인 필요'가 됨
          return (
            <div key={key} className="contents">
              <span>{label}</span>
              <input
                type="time"
                className={`${field} disabled:bg-[#f1efe8] disabled:text-ink-sub`}
                value={value[key] ?? ""}
                disabled={skipped}
                aria-label={`${title} ${label} 시각`}
                onChange={(e) => onChange({ ...value, [key]: e.target.value })}
              />
              {meal ? (
                <button
                  type="button"
                  className={chip(skipped)}
                  aria-pressed={skipped}
                  onClick={() => onChange({ ...value, [key]: skipped ? meal : null })}
                >
                  먹지 않음
                </button>
              ) : (
                <span />
              )}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

export default function DailyRoutineForm() {
  const [weekday, setWeekday] = useState<Routine | null>(null);
  const [weekend, setWeekend] = useState<Routine | null>(null);
  const [usesDefault, setUsesDefault] = useState(false);
  const [error, setError] = useState("");
  // 토글을 껐다 다시 켤 때 되살릴 주말 값. 저장 전에는 서버의 주말 행을 지우지 않음
  const lastWeekend = useRef<Routine | null>(null);

  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(""); // 저장 뒤 안내 한 줄
  // 바뀌는 회차가 있으면 변경 전후 팝업. 미리 본 일과 그대로 저장하려고 같이 들고 있음
  const [pending, setPending] = useState<{ routines: RoutinesInput; changes: RoutineChange[] } | null>(null);

  const apply = (r: DailyRoutines) => {
    setWeekday(r.routines.weekday);
    setWeekend(r.routines.weekend);
    setUsesDefault(r.uses_default_routine);
  };

  // 비운 칸("")은 '먹지 않음'(null)과 달라서 저장하지 않음. 순서 검사는 서버가 함(422 → 칸 표시는 다음 단계)
  const filled = (r: Routine | null) => !r || Object.values(r).every((v) => v !== "");
  const canSave = !!weekday && filled(weekday) && filled(weekend) && !saving;

  const commit = async (routines: RoutinesInput, useCalculated: number[]) => {
    const saved = await saveDailyRoutines(routines, useCalculated);
    apply(saved);
    setDone(saved.changed_count > 0 ? `저장했어요. 복용 시각 ${saved.changed_count}개가 바뀌었어요` : "생활 일과를 저장했어요");
  };

  const applyPending = async (useCalculated: number[]) => {
    if (!pending) return;
    setSaving(true);
    try {
      await commit(pending.routines, useCalculated);
      setPending(null);
    } catch (e) {
      alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
    } finally {
      setSaving(false);
    }
  };

  const save = async () => {
    if (!weekday || !canSave) return;
    const routines = { weekday, weekend };
    setSaving(true);
    setDone("");
    try {
      const { changes: found } = await previewDailyRoutines(routines);
      if (found.length > 0) {
        setPending({ routines, changes: found }); // 변경 전후 팝업에서 [적용]하면 저장
        return;
      }
      await commit(routines, []); // 바뀌는 회차가 없으면 팝업 없이 바로 저장
    } catch (e) {
      alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
    } finally {
      setSaving(false);
    }
  };

  const toggleWeekend = () => {
    if (!weekday) return;
    if (weekend) {
      lastWeekend.current = weekend;
      setWeekend(null); // 저장하면 weekend: null → 주말에도 평일 값을 씀(명세 4-10)
    } else {
      setWeekend(lastWeekend.current ?? { ...weekday }); // 처음 켜면 평일 값으로 채움
    }
  };

  useEffect(() => {
    let alive = true;
    getDailyRoutines()
      .then((r) => alive && apply(r))
      .catch((e: unknown) => alive && setError(e instanceof ApiError ? e.message : "생활 일과를 불러오지 못했어요"));
    return () => {
      alive = false;
    };
  }, []);

  return (
    <section className="mt-10 border-t border-line pt-6">
      <h2 className="text-lg font-bold">생활 일과</h2>
      <p className="mt-1 text-ink-sub">복용 시각을 내 하루에 맞춰 계산해요.</p>
      {error && <p className="mt-3 text-[#c0502a]">{error}</p>}
      {!error && !weekday && <p className="mt-3 text-ink-sub">불러오는 중…</p>}
      {weekday && (
        <>
          {usesDefault && (
            <p className="mt-3 rounded-xl bg-leaf-soft px-4 py-3">아직 기본 일과로 계산하고 있어요. 내 일과로 바꿔 주세요.</p>
          )}
          <button
            type="button"
            role="switch"
            aria-checked={weekend !== null}
            onClick={toggleWeekend}
            className="tap mt-4 flex w-full items-center justify-between rounded-xl border-[1.5px] border-line bg-white px-4"
          >
            <span>평일과 주말 일과가 달라요</span>
            <span
              aria-hidden
              className={`relative h-7 w-12 rounded-full transition-colors ${weekend ? "bg-leaf" : "bg-[#cfd8c8]"}`}
            >
              <span
                className={`absolute top-1 h-5 w-5 rounded-full bg-white transition-all ${weekend ? "left-6" : "left-1"}`}
              />
            </span>
          </button>
          <RoutineFields title={weekend ? "평일 (월~금)" : "매일"} value={weekday} onChange={setWeekday} />
          {weekend && <RoutineFields title="주말 (토·일)" value={weekend} onChange={setWeekend} />}
          <button
            type="button"
            onClick={() => void save()}
            disabled={!canSave}
            className="tap mt-6 w-full rounded-2xl border-[1.5px] border-leaf bg-white py-4 text-lg font-bold text-leaf disabled:border-line disabled:text-ink-sub"
          >
            {saving ? "확인하는 중…" : "일과 저장"}
          </button>
          {done && (
            <p role="status" className="mt-2 text-center text-leaf">
              {done}
            </p>
          )}
          {pending && (
            <RoutineChangePopup
              changes={pending.changes}
              saving={saving}
              onApply={(ids) => void applyPending(ids)}
              onCancel={() => setPending(null)} // 저장하지 않음. 고친 칸은 그대로 둠
            />
          )}
        </>
      )}
    </section>
  );
}
