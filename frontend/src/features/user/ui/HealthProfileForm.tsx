import { type ReactNode, type Ref, useId, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import ProfileHeading from "./ProfileHeading";
import fairyFace from "@/shared/assets/fairy-face.png";
import { ApiError } from "@/shared/api/client";
import {
  saveHealthProfile,
  type ConditionCode,
  type HealthProfile,
  type HealthProfileInput,
} from "@/shared/api/healthProfile";

// 건강 프로필 입력 폼 (REQ-USER-010, 와이어프레임 E-2, 명세 4장 PUT /users/me/health-profile)
// E-2 화면과 처방 저장 전 팝업(B-1-3, B-2)이 같이 써서 features/user에 둡니다.
// 모든 칸은 선택이라 비워도 저장할 수 있습니다. 저장하면 전체 교체됩니다.

const CONDITIONS: { code: Exclude<ConditionCode, "other">; label: string }[] = [
  { code: "hypertension", label: "고혈압" },
  { code: "diabetes", label: "당뇨" },
  { code: "dyslipidemia", label: "이상지질혈증" },
  { code: "heart", label: "심장질환" },
  { code: "kidney", label: "신장질환" },
  { code: "liver", label: "간질환" },
];
const MAX_OTHERS = 5;
const TEXT_LIMIT = 200;
const WEEK = [0, 1, 2, 3, 4, 5, 6, 7];

function WeeklyCount({ label, value, set }: {
  label: string;
  value: number | null;
  set: (value: number | null) => void;
}) {
  const step = "tap rounded-[15px] bg-white text-2xl text-olive-ink shadow-card disabled:bg-olive-muted";
  return (
    <div role="group" aria-label={label} className="flex items-center justify-between gap-2 rounded-[18px] bg-surface-muted p-1">
      <button type="button" className={step} aria-label={`${label} 줄이기`} disabled={!value} onClick={() => set(Math.max(0, (value ?? 0) - 1))}>−</button>
      <select
        aria-label={label}
        className="tap min-w-0 bg-transparent px-2 text-center font-bold text-olive-ink"
        value={value ?? ""}
        onChange={(e) => set(e.target.value === "" ? null : Number(e.target.value))}
      >
        <option value="">미선택</option>
        {WEEK.map((n) => <option key={n} value={n}>주 {n}회</option>)}
      </select>
      <button type="button" className={step} aria-label={`${label} 늘리기`} disabled={value === 7} onClick={() => set((value ?? 0) + 1)}>+</button>
    </div>
  );
}

interface Props {
  ref?: Ref<{ isDirty: () => boolean }>;
  grouped?: boolean;
  initial: HealthProfile | null; // null이면 빈 폼
  isFemale: boolean; // 임신·수유 칸은 여성 회원만 (서버도 막음)
  submitLabel?: string;
  submitDisabled?: boolean;
  onSaved: (saved: HealthProfile) => void;
  children?: (saving: boolean) => ReactNode; // 마지막 칸 아래에 붙일 섹션(E-2 생활 일과)
  beforeSave?: () => Promise<{ ok: boolean; savedNotice?: string }>;
}

function showSaveResult(node: HTMLDivElement | null) {
  node?.scrollIntoView({ block: "center", behavior: "instant" });
}

const numText = (v: number | null | undefined) => (v === null || v === undefined ? "" : String(v));

/** 소수 1자리까지의 숫자, 범위 확인. 비어 있으면 null
 *  범위·자릿수는 서버 DTO(HealthProfileRequest: 키 50~250, 몸무게 10~300, 소수 1자리)와 같습니다. */
function parseMeasure(text: string, min: number, max: number): { value: number | null; error: string } {
  const t = text.trim();
  if (!t) return { value: null, error: "" };
  if (!/^\d+(\.\d)?$/.test(t)) return { value: null, error: "소수 1자리까지 숫자로 입력해 주세요" };
  const n = Number(t);
  if (n < min || n > max) return { value: null, error: `${min}~${max} 사이로 입력해 주세요` };
  return { value: n, error: "" };
}

export default function HealthProfileForm({ ref, grouped = false, initial, isFemale, submitLabel = "저장", submitDisabled, onSaved, children, beforeSave }: Props) {
  const [height, setHeight] = useState(numText(initial?.height_cm));
  const [weight, setWeight] = useState(numText(initial?.weight_kg));
  const [codes, setCodes] = useState<Set<string>>(
    new Set((initial?.conditions ?? []).filter((c) => c.condition_code !== "other").map((c) => c.condition_code)),
  );
  const [others, setOthers] = useState<string[]>(
    (initial?.conditions ?? []).filter((c) => c.condition_code === "other").map((c) => c.condition_text ?? ""),
  );
  // "없음" 칩: 기저질환을 안 고른 것과 "없다고 답한 것"을 화면에서 구분하려고 둡니다.
  // 서버로는 둘 다 빈 배열(conditions: [])로 보냅니다. 저장된 적이 있고 질환이 0개면 "없음"이 켜진 채로 열립니다.
  const [noneChecked, setNoneChecked] = useState(!!initial?.is_registered && (initial?.conditions.length ?? 0) === 0);
  const [allergies, setAllergies] = useState(initial?.allergies ?? "");
  const [pregnant, setPregnant] = useState<boolean | null>(initial?.is_pregnant_or_nursing ?? null);
  const [smoker, setSmoker] = useState<boolean | null>(initial?.is_smoker ?? null);
  const [drinks, setDrinks] = useState<number | null>(initial?.drinks_per_week ?? null);
  const [exercise, setExercise] = useState<number | null>(initial?.exercise_per_week ?? null);
  const [saving, setSaving] = useState(false);
  useImperativeHandle(ref, () => ({
    isDirty: () => {
      const conditions = initial?.conditions ?? [];
      const original = conditions.filter((c) => c.condition_code !== "other");
      const custom = conditions.filter((c) => c.condition_code === "other");
      return height !== numText(initial?.height_cm) || weight !== numText(initial?.weight_kg)
        || allergies !== (initial?.allergies ?? "") || pregnant !== (initial?.is_pregnant_or_nursing ?? null)
        || smoker !== (initial?.is_smoker ?? null) || drinks !== (initial?.drinks_per_week ?? null)
        || exercise !== (initial?.exercise_per_week ?? null)
        || codes.size !== original.length || original.some((c) => !codes.has(c.condition_code))
        || others.length !== custom.length || others.some((text, i) => text !== custom[i].condition_text)
        || noneChecked !== (!!initial?.is_registered && !conditions.length);
    },
  }));
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [saveFailure, setSaveFailure] = useState<{ saved?: string; reason: string } | null>(null);

  const h = parseMeasure(height, 50, 250);
  const w = parseMeasure(weight, 10, 300);
  const profile = useRef<HTMLFieldSetElement>(null);
  const pendingOther = useRef<number | null>(null);
  const addOther = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (pendingOther.current === null) return;
    const input = profile.current?.querySelectorAll<HTMLInputElement>("input[data-other]")[pendingOther.current] ?? addOther.current;
    pendingOther.current = null;
    input?.focus({ preventScroll: true });
    input?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [others.length]);
  const id = useId();
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const errors: Record<string, string> = { ...serverErrors };
  if (h.error) errors.height_cm = h.error;
  if (w.error) errors.weight_kg = w.error;
  if (allergies.length > TEXT_LIMIT) errors.allergies = "200자 이내로 입력해 주세요";
  others.forEach((text, i) => {
    if (!text.trim()) errors[`other-${i}`] = "기타 질환 이름을 입력해 주세요";
  });

  const clearError = (key: keyof HealthProfileInput) => {
    if (!serverErrors[key]) return;
    setServerErrors((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };
  const focusFirstError = () => {
    const target = profile.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (!target) return false;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "center", behavior: "instant" });
    return true;
  };

  // 서버 응답 뒤 입력이 다시 활성화된 시점에 한 번만 이동한다.
  const saveButton = useRef<HTMLButtonElement>(null);
  const pendingFocus = useRef<"error" | "save" | null>(null);
  useLayoutEffect(() => {
    if (saving || !pendingFocus.current) return;
    if (pendingFocus.current === "error") focusFirstError();
    // 일과 오류로 이동한 경우에는 초점을 빼앗지 않는다.
    else if (document.activeElement === document.body) saveButton.current?.focus();
    pendingFocus.current = null;
  }, [saving, serverErrors, checked]);

  const toggleCode = (code: string) => {
    clearError("conditions");
    setNoneChecked(false);
    setCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };
  const clearDialog = useRef<HTMLDialogElement>(null);
  const removeOther = (index: number) => {
    clearError("conditions");
    pendingOther.current = Math.min(index, others.length - 2);
    setChecked((prev) => {
      const next = new Set(prev);
      for (let i = index; i < others.length; i++) {
        if (prev.has(`other-${i + 1}`)) next.add(`other-${i}`);
        else next.delete(`other-${i}`);
      }
      return next;
    });
    setOthers((prev) => prev.filter((_, i) => i !== index));
  };
  const chooseNone = () => {
    clearError("conditions");
    setNoneChecked(true);
    setCodes(new Set());
    setOthers([]);
  };

  const submit = async () => {
    if (saving) return;
    if (Object.keys(errors).length) {
      pendingFocus.current = "error";
      setChecked(new Set(Object.keys(errors)));
      return;
    }
    const body: HealthProfileInput = {
      height_cm: h.value,
      weight_kg: w.value,
      conditions: [
        ...CONDITIONS.filter((c) => codes.has(c.code)).map((c) => ({ condition_code: c.code })),
        ...others.map((text) => ({ condition_code: "other" as const, condition_text: text.trim() })),
      ],
      allergies: allergies.trim() || null,
      is_pregnant_or_nursing: isFemale ? pregnant : null, // 여성 회원이 아니면 값을 보내면 서버가 422로 막음
      is_smoker: smoker,
      drinks_per_week: drinks,
      exercise_per_week: exercise,
    };
    setSaving(true);
    setSaveFailure(null);
    setServerErrors({});
    let savedNotice: string | undefined;
    try {
      const result = await beforeSave?.();
      if (result && !result.ok) {
        pendingFocus.current = "save";
        return;
      }
      savedNotice = result?.savedNotice;
      onSaved(await saveHealthProfile(body)); // PUT은 전체 교체라 화면의 모든 칸을 한 번에 보냄 (빈 칸은 null)
    } catch (e) {
      const fields = e instanceof ApiError && e.fields && Object.keys(e.fields).some(
        (key) => Object.hasOwn(body, key) && (key !== "is_pregnant_or_nursing" || isFemale),
      ) ? e.fields : undefined;
      if (fields) {
        setServerErrors(fields);
        pendingFocus.current = savedNotice ? null : "error";
      }
      if (savedNotice || !fields) {
        const reason = fields ? "입력한 내용을 확인하고 다시 저장해 주세요." : e instanceof ApiError ? e.message : "다시 저장해 주세요.";
        setSaveFailure({ saved: savedNotice, reason });
      }
    } finally {
      setSaving(false);
    }
  };

  const card = grouped ? "mt-6 rounded-3xl bg-white p-4 shadow-card" : "";
  const field = grouped
    ? "tap w-full min-w-0 rounded-2xl border-[1.5px] border-olive-line bg-white px-4 text-lg tabular-nums outline-none focus:border-olive"
    : "tap w-full min-w-0 rounded-xl border-[1.5px] border-line bg-white px-4 text-lg outline-none focus:border-olive";
  const chip = (on: boolean) => grouped
    ? `tap rounded-full px-4 font-bold ${on ? "bg-olive text-white" : "bg-leaf-soft text-olive-ink"}`
    : `tap rounded-xl border-[1.5px] px-4 ${on ? "border-olive bg-leaf-soft font-bold text-olive" : "border-line bg-white"}`;
  const visibleError = (key: string) => errors[key] && (checked.has(key) || serverErrors[key]);
  const validation = (key: string, hasCount = false) => ({
    "aria-invalid": !!visibleError(key),
    "aria-describedby": [visibleError(key) && `${id}-${key}`, hasCount && `${id}-${key}-count`].filter(Boolean).join(" ") || undefined,
    onBlur: () => setChecked((prev) => new Set(prev).add(key)),
  });
  const counter = (key: string, length: number) => (
    <span id={`${id}-${key}-count`} className="mt-1 block text-right text-base tabular-nums text-ink-sub">
      <span aria-hidden="true">{length}/{TEXT_LIMIT}</span>
      <span className="sr-only">최대 {TEXT_LIMIT}자 중 {length}자 입력</span>
    </span>
  );
  const group = (key: keyof HealthProfileInput, label: string) => ({
    ...validation(key), role: "group", "aria-label": label, tabIndex: errors[key] ? -1 : undefined,
  });
  const err = (key: string) => visibleError(key) && (
    <p id={`${id}-${key}`} role="alert" className={`mt-2 break-keep text-error ${grouped ? "" : "text-[15px]"}`}>
      {errors[key]}
    </p>
  );
  const yesNo = (
    key: "is_pregnant_or_nursing" | "is_smoker",
    question: string,
    value: boolean | null,
    set: (v: boolean | null) => void,
    className: string,
  ) => (
    <section {...group(key, question)} className={className}>
      <span className="mb-2 block font-bold">{question}</span>
      <div className={grouped ? "grid grid-cols-2 gap-2 rounded-[18px] bg-surface-muted p-1" : "grid grid-cols-2 gap-2"}>
        {([true, false] as const).map((v) => {
          const answer = v ? "예" : "아니요";
          return (
            <button
              key={answer}
              type="button"
              aria-label={`${question} ${answer}`}
              aria-pressed={value === v}
              className={grouped ? "tap rounded-[15px] text-ink-sub aria-pressed:bg-olive aria-pressed:font-bold aria-pressed:text-white" : chip(value === v)}
              onClick={() => { clearError(key); set(value === v ? null : v); }}
            >
              {answer}
            </button>
          );
        })}
      </div>
      {err(key)}
    </section>
  );
  const weekChips = (value: number | null, set: (v: number | null) => void, label: string) => grouped ? (
    <WeeklyCount value={value} set={set} label={label} />
  ) : (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {WEEK.map((n) => (
        <button key={n} type="button" className={`${chip(value === n)} w-12 px-0`} aria-pressed={value === n} onClick={() => set(value === n ? null : n)}>
          {n}
        </button>
      ))}
    </div>
  );

  return (
    <div
      className="pb-32"
      onFocusCapture={(e) => {
        const target = e.target;
        const bar = saveButton.current?.parentElement;
        if (!grouped || !bar || target.closest("dialog") || bar.contains(target) || !target.matches(":focus-visible")) return;
        const { top, bottom } = target.getBoundingClientRect();
        const start = (document.querySelector("header")?.getBoundingClientRect().bottom ?? 0) + 8;
        const end = bar.getBoundingClientRect().top - 8;
        if (top < start || bottom > end) {
          window.scrollBy({ top: (top + bottom - start - end) / 2, behavior: "instant" });
        }
      }}
    >
      {grouped ? (
        <div className="flex items-center justify-center gap-2 rounded-3xl bg-leaf-soft p-4">
          <div className="size-16 shrink-0 overflow-hidden" aria-hidden="true">
            <img src={fairyFace} alt="" className="h-[68px] w-auto max-w-none -translate-x-[6.25px] -translate-y-[1.25px]" />
          </div>
          <div className="relative min-w-0 rounded-2xl bg-white px-4 py-2 shadow-card before:absolute before:top-1/2 before:-left-1.5 before:size-3 before:-translate-y-1/2 before:rotate-45 before:bg-white">
            <p className="font-fairy text-[22px] max-[360px]:text-[19px] leading-tight text-olive-ink">모두 선택 항목이에요.</p>
            <p className="mt-1 text-balance break-keep text-base text-ink-sub">입력한 정보에 맞춰 가이드를 만들어요.</p>
          </div>
        </div>
      ) : <p className="text-ink-sub">모두 선택 항목이에요. 입력하면 가이드를 내 상황에 맞게 만들어요.</p>}

      <div className={grouped ? "lg:grid lg:grid-cols-2 lg:items-start lg:gap-6" : undefined}>
        <fieldset ref={profile} disabled={saving} className="min-w-0 [&_[aria-invalid=true]]:scroll-mb-40 [&_[aria-invalid=true]]:scroll-mt-3 [&_input[aria-invalid=true]]:border-error">
          <div className={card}>
            {grouped && <ProfileHeading title="기본 정보" />}
            <section className={`grid grid-cols-2 gap-2 ${grouped ? "max-[345px]:grid-cols-1" : "mt-6"}`}>
              <label>
                <span className="mb-2 block font-bold">키{!grouped && " (cm)"}</span>
                <span className="relative block">
                  <input className={grouped ? `${field} pl-3 pr-10` : field} inputMode="decimal" {...validation("height_cm")} value={height} onChange={(e) => { clearError("height_cm"); setHeight(e.target.value); }} placeholder="예: 162.5" />
                  {grouped && <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-ink-sub">cm</span>}
                </span>
                {err("height_cm")}
              </label>
              <label>
                <span className="mb-2 block font-bold">몸무게{!grouped && " (kg)"}</span>
                <span className="relative block">
                  <input className={grouped ? `${field} pl-3 pr-10` : field} inputMode="decimal" {...validation("weight_kg")} value={weight} onChange={(e) => { clearError("weight_kg"); setWeight(e.target.value); }} placeholder="예: 58" />
                  {grouped && <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-ink-sub">kg</span>}
                </span>
                {err("weight_kg")}
              </label>
            </section>

          </div>

          <div className={card}>
            {grouped && <ProfileHeading title="건강 상태" />}
            <section {...group("conditions", "기저질환")} className={grouped ? "" : "mt-6"}>
              <span className="mb-2 block font-bold">기저질환</span>
              <div className="flex flex-wrap gap-2">
                {CONDITIONS.map((c) => (
                  <button key={c.code} type="button" className={chip(codes.has(c.code))} aria-pressed={codes.has(c.code)} onClick={() => toggleCode(c.code)}>
                    {c.label}
                  </button>
                ))}
                <button
                  type="button"
                  className={chip(noneChecked)}
                  aria-pressed={noneChecked}
                  onClick={() => {
                    if (codes.size || others.some((text) => text.trim())) clearDialog.current?.showModal();
                    else chooseNone();
                  }}
                >
                  없음
                </button>
                <dialog ref={clearDialog} aria-labelledby={`${id}-clear`} className="m-auto w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white p-5 text-ink shadow-card backdrop:bg-ink/40">
                  <h2 id={`${id}-clear`} className="text-xl font-bold break-keep">기저질환을 ‘없음’으로 바꿀까요?</h2>
                  <p className="mt-2 break-keep text-ink-sub">선택하거나 직접 입력한 질환이 모두 지워져요.</p>
                  <div className="mt-5 grid grid-cols-2 gap-2 font-bold">
                    <button type="button" className="tap rounded-2xl bg-surface-muted" onClick={() => clearDialog.current?.close()}>취소</button>
                    <button type="button" className="tap rounded-2xl bg-error text-white" onClick={() => {
                      clearDialog.current?.close();
                      chooseNone();
                    }}>모두 지우기</button>
                  </div>
                </dialog>
                <button
                  ref={addOther}
                  type="button"
                  disabled={others.length >= MAX_OTHERS}
                  aria-describedby={`${id}-other-limit`}
                  className={`${chip(false)} disabled:opacity-50`}
                  onClick={() => {
                    clearError("conditions");
                    setNoneChecked(false);
                    pendingOther.current = others.length;
                    setChecked((prev) => {
                      const next = new Set(prev);
                      next.delete(`other-${others.length}`);
                      return next;
                    });
                    setOthers((o) => [...o, ""]);
                  }}
                >
                  + 기타 직접입력
                </button>
              </div>
              <p id={`${id}-other-limit`} className="mt-2 text-base break-keep text-ink-sub">
                기타 질환은 {MAX_OTHERS}개까지 입력할 수 있어요.
              </p>
              {others.map((text, i) => (
                <div key={i} className="mt-2 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2">
                  <input
                    data-other
                    {...validation(`other-${i}`, true)}
                    className={field}
                    value={text}
                    maxLength={TEXT_LIMIT}
                    onChange={(e) => {
                      clearError("conditions");
                      const value = e.target.value;
                      setOthers((o) => o.map((x, j) => (j === i ? value : x)));
                    }}
                    placeholder="예: 갑상선 질환"
                    aria-label={`기타 질환 ${i + 1}`}
                  />
                  <button
                    type="button"
                    aria-label={`기타 질환 ${i + 1} 삭제`}
                    className={grouped ? "tap text-error underline" : "tap text-[15px] text-ink-sub underline"}
                    onClick={() => removeOther(i)}
                  >
                    삭제
                  </button>
                  {counter(`other-${i}`, text.length)}
                  <div className="col-span-full">{err(`other-${i}`)}</div>
                </div>
              ))}
              {err("conditions")}
            </section>

            <div className="mt-6">
              <label htmlFor={`${id}-allergy-input`} className="mb-2 block font-bold">약물·식품 알레르기</label>
              <input
                id={`${id}-allergy-input`}
                {...validation("allergies", true)}
                className={field}
                value={allergies}
                maxLength={TEXT_LIMIT}
                onChange={(e) => { clearError("allergies"); setAllergies(e.target.value); }}
                placeholder="예: 페니실린, 땅콩"
              />
              {counter("allergies", allergies.length)}
              {err("allergies")}
            </div>
            {isFemale && yesNo("is_pregnant_or_nursing", "임신·수유 중인가요?", pregnant, setPregnant, "mt-6")}
          </div>

          <div className={grouped ? `${card} grid grid-cols-[repeat(auto-fit,minmax(min(100%,13.5em),1fr))] gap-x-6 break-keep [&>h2]:col-span-full [&>section:first-of-type]:col-span-full` : ""}>
            {grouped && <ProfileHeading title="생활 습관" />}
            {yesNo("is_smoker", "담배를 피우나요?", smoker, setSmoker, grouped ? "" : "mt-6")}

            <section {...group("drinks_per_week", "술은 일주일에 몇 번 마셔요?")} className="mt-6">
              <span className="mb-2 block font-bold">술은 일주일에 몇 번 마셔요?</span>
              {weekChips(drinks, (value) => { clearError("drinks_per_week"); setDrinks(value); }, "음주 횟수")}
              {err("drinks_per_week")}
            </section>

            <section {...group("exercise_per_week", "운동은 일주일에 몇 번 해요?")} className="mt-6">
              <span className="mb-2 block font-bold">운동은 일주일에 몇 번 해요?</span>
              {weekChips(exercise, (value) => { clearError("exercise_per_week"); setExercise(value); }, "운동 횟수")}
              {err("exercise_per_week")}
            </section>
          </div>

        </fieldset>
        {children && <div className="min-w-0">{children(saving)}</div>}
      </div>

      {saveFailure && (
        <div ref={showSaveResult} role="alert" className="mt-4 rounded-2xl bg-whitegold-light p-4 leading-7 break-keep text-sun-ink">
          {saveFailure.saved && <p className="mb-1 font-bold">{saveFailure.saved}</p>}
          <p>건강 프로필을 저장하지 못했어요. {saveFailure.reason}</p>
          {Object.keys(errors).length > 0 && (
            <button type="button" className="tap font-bold underline" onClick={focusFirstError}>입력 오류 확인하기</button>
          )}
        </div>
      )}
      <div className="app-bar bg-cream px-4 pt-4 pb-[max(16px,env(safe-area-inset-bottom))] [@media(max-height:420px)]:pt-1 [@media(max-height:420px)]:pb-[max(4px,env(safe-area-inset-bottom))]">
        <button ref={saveButton} onClick={submit} disabled={saving || submitDisabled} className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold [@media(max-height:420px)]:py-1">
          {saving ? "저장 중…" : submitLabel}
        </button>
      </div>
    </div>
  );
}
