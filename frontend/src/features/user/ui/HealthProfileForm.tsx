import { type ReactNode, useState } from "react";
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
const WEEK = [0, 1, 2, 3, 4, 5, 6, 7];

function WeeklyCount({ label, value, set }: {
  label: string;
  value: number | null;
  set: (value: number | null) => void;
}) {
  const step = "tap rounded-[15px] bg-white text-2xl text-olive-ink shadow-card disabled:bg-olive-muted";
  return (
    <div role="group" aria-label={label} className="flex items-center justify-between rounded-[18px] bg-surface-muted p-1">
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
  grouped?: boolean;
  initial: HealthProfile | null; // null이면 빈 폼
  isFemale: boolean; // 임신·수유 칸은 여성 회원만 (서버도 막음)
  submitLabel?: string;
  onSaved: (saved: HealthProfile) => void;
  children?: ReactNode; // 마지막 칸 아래에 붙일 섹션(E-2 생활 일과)
  beforeSave?: () => Promise<boolean>; // 프로필 저장 전에 먼저 할 일(E-2 생활 일과). false면 프로필도 저장하지 않음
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

export default function HealthProfileForm({ grouped = false, initial, isFemale, submitLabel = "저장", onSaved, children, beforeSave }: Props) {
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
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});

  const h = parseMeasure(height, 50, 250);
  const w = parseMeasure(weight, 10, 300);
  const othersError = others.some((o) => !o.trim()) ? "기타 질환 이름을 입력해 주세요" : "";
  const canSave = !saving && !h.error && !w.error && !othersError && allergies.length <= 200;

  const toggleCode = (code: string) => {
    setNoneChecked(false);
    setCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };
  const chooseNone = () => {
    setNoneChecked(true);
    setCodes(new Set());
    setOthers([]);
  };

  const submit = async () => {
    if (!canSave) return;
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
    setServerErrors({});
    try {
      if (beforeSave && !(await beforeSave())) return; // 생활 일과 팝업 취소 등 → 프로필도 저장하지 않음
      onSaved(await saveHealthProfile(body)); // PUT은 전체 교체라 화면의 모든 칸을 한 번에 보냄 (빈 칸은 null)
    } catch (e) {
      if (e instanceof ApiError && e.fields) setServerErrors(e.fields);
      else alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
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
  const err = (msg?: string) => (msg ? <p className={grouped ? "mt-2 text-error" : "mt-2 text-[15px] text-error"}>{msg}</p> : null);
  const yesNo = (value: boolean | null, set: (v: boolean | null) => void, labels: [string, string]) => (
    <div className={grouped ? "grid grid-cols-2 gap-2 rounded-[18px] bg-surface-muted p-1" : "grid grid-cols-2 gap-2"}>
      {([true, false] as const).map((v, i) => (
        <button key={i} type="button" className={grouped ? "tap rounded-[15px] text-ink-sub aria-pressed:bg-olive aria-pressed:font-bold aria-pressed:text-white" : chip(value === v)} aria-pressed={value === v} onClick={() => set(value === v ? null : v)}>
          {labels[i]}
        </button>
      ))}
    </div>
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
    <div className="pb-32">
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
        <div className="min-w-0">
          <div className={card}>
            {grouped && <ProfileHeading title="기본 정보" />}
            <section className={`grid grid-cols-2 gap-2 ${grouped ? "max-[345px]:grid-cols-1" : "mt-6"}`}>
              <label>
                <span className="mb-2 block font-bold">키{!grouped && " (cm)"}</span>
                <span className="relative block">
                  <input className={grouped ? `${field} pl-3 pr-10` : field} inputMode="decimal" value={height} onChange={(e) => setHeight(e.target.value)} placeholder="예: 162.5" />
                  {grouped && <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-ink-sub">cm</span>}
                </span>
                {err(h.error || serverErrors.height_cm)}
              </label>
              <label>
                <span className="mb-2 block font-bold">몸무게{!grouped && " (kg)"}</span>
                <span className="relative block">
                  <input className={grouped ? `${field} pl-3 pr-10` : field} inputMode="decimal" value={weight} onChange={(e) => setWeight(e.target.value)} placeholder="예: 58" />
                  {grouped && <span className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-ink-sub">kg</span>}
                </span>
                {err(w.error || serverErrors.weight_kg)}
              </label>
            </section>

          </div>

          <div className={card}>
            {grouped && <ProfileHeading title="건강 상태" />}
            <section className={grouped ? "" : "mt-6"}>
              <span className="mb-2 block font-bold">기저질환</span>
              <div className="flex flex-wrap gap-2">
                {CONDITIONS.map((c) => (
                  <button key={c.code} type="button" className={chip(codes.has(c.code))} aria-pressed={codes.has(c.code)} onClick={() => toggleCode(c.code)}>
                    {c.label}
                  </button>
                ))}
                <button type="button" className={chip(noneChecked)} aria-pressed={noneChecked} onClick={chooseNone}>
                  없음
                </button>
                {others.length < MAX_OTHERS && (
                  <button
                    type="button"
                    className={chip(false)}
                    onClick={() => {
                      setNoneChecked(false);
                      setOthers((o) => [...o, ""]);
                    }}
                  >
                    + 기타 직접입력
                  </button>
                )}
              </div>
              {others.map((text, i) => (
                <div key={i} className="mt-2 flex items-center gap-2">
                  <input
                    className={field}
                    value={text}
                    maxLength={200}
                    onChange={(e) => setOthers((o) => o.map((x, j) => (j === i ? e.target.value : x)))}
                    placeholder="예: 갑상선 질환"
                    aria-label={`기타 질환 ${i + 1}`}
                  />
                  <button type="button" className={grouped ? "tap text-error underline" : "tap text-[15px] text-ink-sub underline"} onClick={() => setOthers((o) => o.filter((_, j) => j !== i))}>
                    삭제
                  </button>
                </div>
              ))}
              {err(othersError || serverErrors.conditions)}
            </section>

            <label className="mt-6 block">
              <span className="mb-2 block font-bold">약물·식품 알레르기</span>
              <input className={field} value={allergies} maxLength={200} onChange={(e) => setAllergies(e.target.value)} placeholder="예: 페니실린, 땅콩" />
              {err(serverErrors.allergies)}
            </label>
            {isFemale && (
              <section className="mt-6">
                <span className="mb-2 block font-bold">임신·수유 중인가요?</span>
                {yesNo(pregnant, setPregnant, ["예", "아니요"])}
                {err(serverErrors.is_pregnant_or_nursing)}
              </section>
            )}

          </div>

          <div className={grouped ? `${card} sm:grid sm:grid-cols-2 lg:max-xl:grid-cols-1 sm:gap-x-6 [&>h2]:col-span-full [&>section:first-of-type]:col-span-full` : ""}>
            {grouped && <ProfileHeading title="생활 습관" />}
            <section className={grouped ? "" : "mt-6"}>
              <span className="mb-2 block font-bold">담배를 피우나요?</span>
              {yesNo(smoker, setSmoker, ["예", "아니요"])}
            </section>

            <section className="mt-6">
              <span className="mb-2 block font-bold">술은 일주일에 몇 번 마셔요?</span>
              {weekChips(drinks, setDrinks, "음주 횟수")}
              {err(serverErrors.drinks_per_week)}
            </section>

            <section className="mt-6">
              <span className="mb-2 block font-bold">운동은 일주일에 몇 번 해요?</span>
              {weekChips(exercise, setExercise, "운동 횟수")}
              {err(serverErrors.exercise_per_week)}
            </section>
          </div>

        </div>
        {children && <div className="min-w-0">{children}</div>}
      </div>

      <div className="app-bar bg-cream px-4 pt-4 pb-[max(16px,env(safe-area-inset-bottom))]">
        <button onClick={submit} disabled={!canSave} className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold">
          {saving ? "저장 중…" : submitLabel}
        </button>
      </div>
    </div>
  );
}
