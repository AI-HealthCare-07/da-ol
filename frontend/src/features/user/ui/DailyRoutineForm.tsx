import { type Ref, useEffect, useImperativeHandle, useRef, useState } from "react";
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
import ProfileHeading, { ProfileIcon } from "./ProfileHeading";
import RoutineChangePopup from "./RoutineChangePopup";

// E-2 생활 일과 섹션 (REQ-USER-013·MED-011, 명세 4-10 GET·PUT /users/me/daily-routines)
// 저장 버튼은 E-2 아래 [저장] 하나(와이어프레임). [저장]을 누르면 프로필보다 먼저 `saveIfChanged()`를 부릅니다:
// 일과를 바꿨으면 미리 보기 → (바뀌는 회차가 있으면) 변경 전후 팝업 → 일과 저장. 팝업에서 취소하면 프로필도 저장하지 않게 false.
// 일과를 먼저 처리하는 이유: 취소할 수 있는 건 일과뿐이라, 일과가 정해진 뒤 프로필을 저장해야 반쪽 저장이 생기지 않음.
// 입력 전이면 서버가 기본 일과를 돌려주므로 그 값을 칸에 채우고 안내를 보여 줍니다(손대지 않으면 저장하지 않음).

// meal: 끼니 칸이면 [먹지 않음]을 다시 끌 때 넣을 기본 시각(명세 4-10 기본 일과)
const FIELDS: { key: keyof Routine; label: string; meal?: string }[] = [
  { key: "wake_time", label: "기상" },
  { key: "breakfast_time", label: "아침", meal: "08:00" },
  { key: "lunch_time", label: "점심", meal: "12:30" },
  { key: "dinner_time", label: "저녁", meal: "18:30" },
  { key: "sleep_time", label: "취침" },
];

const field = "tap w-full min-w-0 rounded-2xl border-[1.5px] border-olive-line bg-white px-2 text-lg tabular-nums outline-none focus:border-olive";
const chip = (on: boolean) =>
  `tap rounded-full px-2 font-bold ${on ? "bg-olive text-white" : "bg-leaf-soft text-olive-ink"}`;

function RoutineFields({
  title,
  value,
  onChange,
  errors,
}: {
  title: string;
  value: Routine;
  onChange: (next: Routine) => void;
  errors: Record<string, string>; // 이 일과 종류의 서버 422 사유. 키는 칸 이름(lunch_time), 일과 전체는 ""
}) {
  return (
    <fieldset className="mt-6 min-w-0">
      <legend className="mb-2 text-lg font-extrabold text-olive-ink">{title}</legend>
      <div className="grid grid-cols-[4rem_minmax(0,1fr)_auto] items-center gap-2 max-[378px]:grid-cols-[4rem_minmax(0,1fr)]">
        {FIELDS.map(({ key, label, meal }) => {
          const skipped = value[key] === null; // 끼니 null = 먹지 않음 → 그 끼니에 기대는 회차는 '확인 필요'가 됨
          const err = errors[key];
          return (
            <div key={key} className="contents">
              <span className="flex items-center gap-1.5 font-medium">
                <ProfileIcon name={meal ? "식사" : key === "wake_time" ? "기상" : "취침"} />
                {label}
              </span>
              <input
                type="time"
                className={`${field} disabled:bg-surface-muted disabled:text-ink-sub aria-invalid:border-error`}
                value={value[key] ?? ""}
                disabled={skipped}
                aria-label={`${title} ${label} 시각`}
                aria-invalid={!!err}
                onChange={(e) => onChange({ ...value, [key]: e.target.value })}
              />
              {meal ? (
                <button
                  type="button"
                  className={`${chip(skipped)} max-[378px]:col-start-2`}
                  aria-pressed={skipped}
                  onClick={() => onChange({ ...value, [key]: skipped ? meal : null })}
                >
                  먹지 않음
                </button>
              ) : (
                <span className="max-[378px]:hidden" />
              )}
              {err && <p className="col-span-full text-base text-error">{err}</p>}
            </div>
          );
        })}
      </div>
      {errors[""] && <p className="mt-2 text-base text-error">{errors[""]}</p>}
    </fieldset>
  );
}

export interface DailyRoutineHandle {
  /** 바꾼 게 없거나 저장했으면 true(바뀐 복용 시각 수 포함), 팝업 취소·검사 실패면 false */
  saveIfChanged: () => Promise<{ ok: boolean; changedCount: number }>;
}

const same = (a: RoutinesInput | null, b: RoutinesInput) => JSON.stringify(a) === JSON.stringify(b);

export default function DailyRoutineForm({ ref }: { ref?: Ref<DailyRoutineHandle> }) {
  const [weekday, setWeekday] = useState<Routine | null>(null);
  const [weekend, setWeekend] = useState<Routine | null>(null);
  const [usesDefault, setUsesDefault] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(""); // [저장]을 막은 이유(빈 칸 등)
  // 서버 422 `fields`(예: "routines.weekday.lunch_time" → "점심은 아침보다 늦게 입력해 주세요"). 다시 저장할 때 지움
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  // 토글을 껐다 다시 켤 때 되살릴 주말 값. 저장 전에는 서버의 주말 행을 지우지 않음
  const section = useRef<HTMLElement>(null);
  const lastWeekend = useRef<Routine | null>(null);
  // 마지막으로 받거나 저장한 일과. 이것과 같으면 [저장] 때 일과는 건너뜀
  const saved = useRef<RoutinesInput | null>(null);

  const [applying, setApplying] = useState(false);
  // 바뀌는 회차가 있으면 변경 전후 팝업. [적용]·[취소]가 saveIfChanged의 결과를 정함
  const [pending, setPending] = useState<{
    routines: RoutinesInput;
    changes: RoutineChange[];
    resolve: (r: { ok: boolean; changedCount: number }) => void;
  } | null>(null);

  const apply = (r: DailyRoutines) => {
    setWeekday(r.routines.weekday);
    setWeekend(r.routines.weekend);
    setUsesDefault(r.uses_default_routine);
    saved.current = { weekday: r.routines.weekday, weekend: r.routines.weekend };
  };

  // 비운 칸("")은 '먹지 않음'(null)과 달라서 저장하지 않음. 순서 검사는 서버가 함(422 → 칸 표시는 다음 단계)
  const filled = (r: Routine | null) => !r || Object.values(r).every((v) => v !== "");

  /** 422면 칸 아래에 사유를 띄우고 true. 그 밖의 오류는 false(부르는 쪽이 안내) */
  const showFieldErrors = (e: unknown) => {
    if (!(e instanceof ApiError) || !e.fields) return false;
    setFieldErrors(e.fields);
    setNotice("생활 일과를 확인해 주세요");
    return true;
  };
  const errorsFor = (day: "weekday" | "weekend") => {
    const prefix = `routines.${day}`;
    const out: Record<string, string> = {};
    for (const [k, v] of Object.entries(fieldErrors)) {
      if (k === prefix) out[""] = v; // 칸을 하나로 못 집는 경우(같은 시각 겹침 등)
      else if (k.startsWith(`${prefix}.`)) out[k.slice(prefix.length + 1)] = v;
    }
    return out;
  };

  const commit = async (routines: RoutinesInput, useCalculated: number[]) => {
    const r = await saveDailyRoutines(routines, useCalculated);
    apply(r);
    return r.changed_count;
  };

  useImperativeHandle(ref, () => ({
    saveIfChanged: async () => {
      setNotice("");
      setFieldErrors({});
      if (!weekday) return { ok: true, changedCount: 0 }; // 못 불러왔으면 프로필만 저장
      const routines = { weekday, weekend };
      if (same(saved.current, routines)) return { ok: true, changedCount: 0 };
      if (!filled(weekday) || !filled(weekend)) {
        setNotice("생활 일과에 비어 있는 시각이 있어요. 시각을 넣거나 [먹지 않음]을 눌러 주세요");
        return { ok: false, changedCount: 0 };
      }
      try {
        const { changes } = await previewDailyRoutines(routines);
        if (changes.length === 0) return { ok: true, changedCount: await commit(routines, []) };
        return await new Promise((resolve) => setPending({ routines, changes, resolve }));
      } catch (e) {
        if (!showFieldErrors(e))
          setNotice(e instanceof ApiError ? e.message : "생활 일과를 저장하지 못했어요. 다시 시도해 주세요");
        return { ok: false, changedCount: 0 };
      }
    },
  }));

  const applyPending = async (useCalculated: number[]) => {
    if (!pending) return;
    setApplying(true);
    try {
      const changedCount = await commit(pending.routines, useCalculated);
      pending.resolve({ ok: true, changedCount });
      setPending(null);
    } catch (e) {
      if (showFieldErrors(e)) {
        cancelPending(); // 미리 보기 뒤 처방이 바뀌어 저장 때 422가 난 경우: 팝업을 닫고 칸에 사유를 보여 줌
        return;
      }
      alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요"); // 팝업은 둔 채 다시 [적용]할 수 있게
    } finally {
      setApplying(false);
    }
  };

  const cancelPending = () => {
    pending?.resolve({ ok: false, changedCount: 0 }); // 일과도 프로필도 저장하지 않음. 고친 칸은 그대로
    setPending(null);
  };

  const loaded = weekday !== null;
  useEffect(() => {
    if (loaded && window.location.hash === "#routine") section.current?.scrollIntoView();
  }, [loaded]);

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
    <section ref={section} id="routine" className="mt-6 scroll-mt-20 rounded-3xl bg-white p-4 shadow-card">
      <ProfileHeading title="생활 일과" />
      <p className="break-keep text-ink-sub">복용 시각을 내 하루에 맞춰 계산해요.</p>
      {error && <p className="mt-4 text-error">{error}</p>}
      {!error && !weekday && <p className="mt-4 text-ink-sub">불러오는 중…</p>}
      {weekday && (
        <>
          {usesDefault && (
            <p className="mt-2 rounded-xl bg-whitegold-light px-4 py-2 leading-7 break-keep text-sun-ink">
              지금은 기본 일과를 사용하고 있어요. 아래 시간을 내 일과에 맞게 바꿔 주세요.
            </p>
          )}
          <button
            type="button"
            role="switch"
            aria-checked={weekend !== null}
            onClick={toggleWeekend}
            className="tap mt-4 flex w-full items-center justify-between gap-2 rounded-2xl bg-cream px-4 py-2 text-left font-bold break-keep aria-checked:bg-leaf-soft aria-checked:text-olive-ink"
          >
            <span>평일과 주말 일과가 달라요</span>
            <span
              aria-hidden
              className={`relative h-7 w-12 shrink-0 rounded-full transition-colors motion-reduce:transition-none ${weekend ? "bg-olive" : "bg-olive-line"}`}
            >
              <span
                className={`absolute top-1 h-5 w-5 rounded-full bg-white left-1 transition-transform motion-reduce:transition-none ${weekend ? "translate-x-5" : ""}`}
              />
            </span>
          </button>
          <RoutineFields
            title={weekend ? "평일 (월~금)" : "매일"}
            value={weekday}
            onChange={setWeekday}
            errors={errorsFor("weekday")}
          />
          {weekend && (
            <RoutineFields title="주말 (토·일)" value={weekend} onChange={setWeekend} errors={errorsFor("weekend")} />
          )}
          {notice && (
            <p role="alert" className="mt-4 text-base text-error">
              {notice}
            </p>
          )}
          {pending && (
            <RoutineChangePopup
              changes={pending.changes}
              saving={applying}
              onApply={(ids) => void applyPending(ids)}
              onCancel={cancelPending}
            />
          )}
        </>
      )}
    </section>
  );
}
