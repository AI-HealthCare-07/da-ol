import { type Ref, useCallback, useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import TimeField from "@/shared/ui/TimeField";
import { isClockTime } from "@/shared/lib/clockTime";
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
// 적용을 취소하면 두 요청 모두 보내지 않는다. 일과 저장 후 프로필 저장은 별도 요청이다.
// 입력 전이면 서버가 기본 일과를 돌려주므로 그 값을 칸에 채우고 안내를 보여 줍니다(손대지 않으면 저장하지 않음).

// meal: [먹지 않음]을 끌 때 복원할 시각이 없는 경우에만 쓰는 기본값(명세 4-10)
const FIELDS: { key: keyof Routine; label: string; meal?: string }[] = [
  { key: "wake_time", label: "기상" },
  { key: "breakfast_time", label: "아침", meal: "08:00" },
  { key: "lunch_time", label: "점심", meal: "12:30" },
  { key: "dinner_time", label: "저녁", meal: "18:30" },
  { key: "sleep_time", label: "취침" },
];

const chip = (on: boolean) =>
  `tap rounded-full px-2 font-bold ${on ? "bg-olive text-white" : "bg-leaf-soft text-olive-ink"}`;

function RoutineFields({
  title,
  value,
  onChange,
  onToggleMeal,
  errors,
}: {
  title: string;
  value: Routine;
  onChange: (next: Routine) => void;
  onToggleMeal: (key: keyof Routine, defaultTime: string) => void;
  errors: Record<string, string>; // 이 일과 종류의 서버 422 사유. 키는 칸 이름(lunch_time), 일과 전체는 ""
}) {
  const id = useId();
  return (
    <fieldset className="@container mt-6 min-w-0">
      <legend className="mb-2 text-lg font-extrabold text-olive-ink">{title}</legend>
      {errors[""] && <p role="alert" tabIndex={-1} className="mb-2 break-keep text-error">{errors[""]}</p>}
      {/* 글자 크기에 비해 일과 칸이 좁으면 시각과 시계 버튼이 보이도록 버튼을 아래로 내린다. */}
      <div className="grid grid-cols-[4rem_minmax(0,1fr)] items-center gap-2 @min-[19.5em]:grid-cols-[4rem_minmax(0,1fr)_auto]">
        {FIELDS.map(({ key, label, meal }) => {
          const skipped = value[key] === null; // 끼니 null = 먹지 않음 → 그 끼니에 기대는 회차는 '확인 필요'가 됨
          const err = errors[key];
          const errorId = err ? `${id}-${key}` : undefined;
          return (
            <div key={key} className="contents">
              <span className="flex items-center gap-1.5 font-medium">
                <ProfileIcon name={meal ? "식사" : key === "wake_time" ? "기상" : "취침"} />
                {label}
              </span>
              <TimeField
                label={`${title} ${label} 시각`}
                value={value[key] ?? ""}
                disabled={skipped}
                errorId={errorId}
                onChange={(time) => onChange({ ...value, [key]: time })}
              />
              {meal ? (
                <button
                  type="button"
                  className={`${chip(skipped)} col-start-2 @min-[19.5em]:col-start-auto`}
                  aria-label={`${title} ${label} 먹지 않음`}
                  aria-pressed={skipped}
                  aria-describedby={skipped ? errorId : undefined}
                  onClick={() => onToggleMeal(key, meal)}
                >
                  먹지 않음
                </button>
              ) : (
                <span className="hidden @min-[19.5em]:block" />
              )}
              {err && <p id={errorId} role="alert" tabIndex={-1} className="col-span-full text-base break-keep text-error">{err}</p>}
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}

// 변경 건수가 0이어도 일과는 저장된 것이다. 요청을 보내지 않았거나 실패한 경우에는 건수가 없다.
type RoutineResult = { ok: boolean; changedCount?: number };

export interface DailyRoutineHandle {
  isDirty: () => boolean;
  /** 바꾼 게 없거나 저장했으면 true(바뀐 복용 시각 수 포함), 팝업 취소·검사 실패면 false */
  saveIfChanged: () => Promise<RoutineResult>;
}

const same = (a: RoutinesInput | null, b: RoutinesInput) => JSON.stringify(a) === JSON.stringify(b);

interface Props {
  ref?: Ref<DailyRoutineHandle>;
  saving: boolean;
  onLoadState: (state: "loading" | "failed" | "ready") => void;
}

export default function DailyRoutineForm({ ref, saving, onLoadState }: Props) {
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
  // 주말 입력란을 닫았다 열어도 끼니별 직전 시각을 유지한다. 저장 요청에는 포함하지 않는다.
  const mealTimes = useRef<Record<"weekday" | "weekend", Partial<Routine>>>({ weekday: {}, weekend: {} });
  // 마지막으로 받거나 저장한 일과. 이것과 같으면 [저장] 때 일과는 건너뜀
  const saved = useRef<RoutinesInput | null>(null);

  const [applying, setApplying] = useState(false);
  // 바뀌는 회차가 있으면 변경 전후 팝업. [적용]·[취소]가 saveIfChanged의 결과를 정함
  const [pending, setPending] = useState<{
    error?: string;
    routines: RoutinesInput;
    changes: RoutineChange[];
    resolve: (r: RoutineResult) => void;
  } | null>(null);

  const apply = useCallback((r: DailyRoutines) => {
    setWeekday(r.routines.weekday);
    setWeekend(r.routines.weekend);
    setUsesDefault(r.uses_default_routine);
    saved.current = { weekday: r.routines.weekday, weekend: r.routines.weekend };
  }, []);

  // 저장 시에만 첫 오류로 이동한다. 입력을 고치는 동안에는 다음 칸으로 초점을 옮기지 않는다.
  const focusError = useRef(false);
  useLayoutEffect(() => {
    if (saving || !focusError.current) return;
    focusError.current = false;
    const target = section.current?.querySelector<HTMLElement>('input[aria-invalid="true"]:enabled, [role="alert"]');
    if (!target) return;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "center", behavior: "instant" });
  }, [fieldErrors, notice, saving]);

  const changeRoutine = (day: "weekday" | "weekend", next: Routine) => {
    const prev = day === "weekday" ? weekday : weekend;
    const prefix = `routines.${day}`;
    setFieldErrors((errors) => {
      const remaining = { ...errors };
      delete remaining[prefix];
      for (const { key } of FIELDS) {
        if (next[key] !== prev?.[key]) delete remaining[`${prefix}.${key}`];
      }
      return remaining;
    });
    if (day === "weekday") setWeekday(next);
    else setWeekend(next);
  };

  /** 422면 칸 아래에 사유를 띄우고 true. 그 밖의 오류는 false(부르는 쪽이 안내) */
  const showFieldErrors = (e: unknown) => {
    if (!(e instanceof ApiError) || !e.fields) return false;
    focusError.current = true;
    setFieldErrors(e.fields);
    if (!Object.keys(e.fields).some((key) => /^routines\.(weekday|weekend)(\.|$)/.test(key))) setNotice(e.message);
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
    isDirty: () => !!weekday && !same(saved.current, { weekday, weekend }),
    saveIfChanged: async () => {
      setNotice("");
      setFieldErrors({});
      if (!weekday) return { ok: !!error }; // 조회 실패가 확정된 경우에만 프로필 단독 저장
      const routines = { weekday, weekend };
      if (same(saved.current, routines)) return { ok: true };
      const invalidTimes: Record<string, string> = {};
      for (const day of ["weekday", "weekend"] as const) {
        for (const { key, label, meal } of FIELDS) {
          const time = routines[day]?.[key];
          if (time === "") {
            invalidTimes[`routines.${day}.${key}`] = meal
              ? `${label} 시각을 입력하거나 ‘먹지 않음’을 눌러 주세요.`
              : `${label} 시각을 입력해 주세요.`;
          } else if (time != null && !isClockTime(time)) {
            invalidTimes[`routines.${day}.${key}`] = "00:00부터 23:59까지 네 자리 숫자로 입력해 주세요.";
          }
        }
      }
      if (Object.keys(invalidTimes).length) {
        focusError.current = true;
        setFieldErrors(invalidTimes);
        return { ok: false };
      }
      try {
        const { changes } = await previewDailyRoutines(routines);
        if (changes.length === 0) return { ok: true, changedCount: await commit(routines, []) };
        return await new Promise((resolve) => setPending({ routines, changes, resolve }));
      } catch (e) {
        if (!showFieldErrors(e)) {
          focusError.current = true;
          setNotice(e instanceof ApiError ? e.message : "생활 일과를 저장하지 못했어요. 다시 시도해 주세요");
        }
        return { ok: false };
      }
    },
  }));

  const applyPending = async (useCalculated: number[]) => {
    if (!pending || applying) return;
    setPending({ ...pending, error: undefined });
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
      setPending({ ...pending, error: e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 적용해 주세요." });
    } finally {
      setApplying(false);
    }
  };

  const cancelPending = () => {
    pending?.resolve({ ok: false }); // 일과도 프로필도 저장하지 않음. 고친 칸은 그대로
    setPending(null);
  };

  const loaded = weekday !== null;
  useEffect(() => {
    if (loaded && window.location.hash === "#routine") section.current?.scrollIntoView();
  }, [loaded]);

  const toggleMeal = (day: "weekday" | "weekend", key: keyof Routine, defaultTime: string) => {
    const routine = day === "weekday" ? weekday : weekend;
    if (!routine) return;
    const times = mealTimes.current[day];
    const current = routine[key];
    if (current !== null) times[key] = current;
    const next = current === null ? times[key] || defaultTime : null;
    changeRoutine(day, { ...routine, [key]: next });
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

  const loading = useRef(false);
  const load = useCallback(() => {
    if (loading.current) return;
    loading.current = true;
    getDailyRoutines()
      .then((r) => {
        apply(r);
        onLoadState("ready");
      })
      .catch((e: unknown) => {
        setError(e instanceof ApiError && e.message ? e.message : "잠시 후 다시 시도해 주세요.");
        onLoadState("failed");
      })
      .finally(() => { loading.current = false; });
  }, [apply, onLoadState]);

  useEffect(load, [load]);

  return (
    <section ref={section} id="routine" className="mt-6 scroll-mt-20 rounded-3xl bg-white p-4 shadow-card [&_input]:scroll-mt-3">
      <ProfileHeading title="생활 일과" />
      {error ? (
        <div className="pb-2 text-center break-keep">
          <div role="alert">
            <p className="text-balance font-bold">생활 일과를 불러오지 못했어요</p>
            <p className="mt-2 text-balance text-ink-sub">{error}</p>
          </div>
          <button
            type="button"
            className="tap mt-4 rounded-2xl bg-leaf-soft px-6 font-bold text-olive-ink"
            disabled={saving}
            onClick={() => {
              setError("");
              onLoadState("loading");
              load();
            }}
          >
            일과 다시 불러오기
          </button>
        </div>
      ) : !weekday ? (
        <p role="status" className="text-center text-ink-sub">생활 일과를 불러오는 중…</p>
      ) : (
        <p className="break-keep text-ink-sub">복용 시각을 내 하루에 맞춰 계산해요.</p>
      )}
      {weekday && (
        <>
          {usesDefault && (
            <p className="mt-2 rounded-xl bg-whitegold-light px-4 py-2 leading-7 break-keep text-sun-ink">
              지금은 기본 일과를 사용하고 있어요. 아래 시간을 내 일과에 맞게 바꿔 주세요.
            </p>
          )}
          <fieldset disabled={saving} className="min-w-0 disabled:opacity-60">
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
                className={`relative h-7 w-12 shrink-0 rounded-full transition-colors motion-reduce:transition-none ${weekend ? "bg-olive" : "bg-ink-sub/75"}`}
              >
                <span
                  className={`absolute top-1 h-5 w-5 rounded-full bg-white left-1 transition-transform motion-reduce:transition-none ${weekend ? "translate-x-5" : ""}`}
                />
              </span>
            </button>
            <RoutineFields
              title={weekend ? "평일 (월~금)" : "매일"}
              value={weekday}
              onChange={(next) => changeRoutine("weekday", next)}
              onToggleMeal={(key, time) => toggleMeal("weekday", key, time)}
              errors={errorsFor("weekday")}
            />
            {weekend && (
              <RoutineFields
                title="주말 (토·일)"
                value={weekend}
                onChange={(next) => changeRoutine("weekend", next)}
                onToggleMeal={(key, time) => toggleMeal("weekend", key, time)}
                errors={errorsFor("weekend")}
              />
            )}
          </fieldset>
          {notice && (
            <p role="alert" tabIndex={-1} className="mt-4 text-base text-error">
              {notice}
            </p>
          )}
          {pending && (
            <RoutineChangePopup
              changes={pending.changes}
              error={pending.error}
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
