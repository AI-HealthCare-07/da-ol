import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DemoKakaoNotice, needsProfilePrompt, ProfilePrompt, useProfilePrompt } from "@/features/user";
import { DrugSearch, type PickedDrug } from "@/features/prescription";
import { ApiError } from "@/shared/api/client";
import {
  createManualPrescription,
  DOSE_TIMING_OPTIONS,
  DOSE_UNITS,
  doseAmountError,
  MEAL_OPTIONS,
  type DoseTiming,
  type DrugInput,
  type Meal,
} from "@/shared/api/prescriptions";
import { isValidDate } from "@/shared/lib/date";
import { extraIngredient } from "@/shared/lib/drug";
import { useRoutineToday } from "@/shared/lib/useRoutineToday";

// B-1-3 직접 입력 (REQ-MED-001 1차 축소 범위, 명세 4장 POST /prescriptions, 와이어프레임 B-1-3)
// - 약 여러 개를 한 처방으로 한 번에 저장합니다. 병원명·메모는 2차.
// - 1일 횟수를 고르면 회차 조건을 미리 채워서 '복용 조건 확인 필요'가 생기지 않게 합니다.
// - 복용 시각은 회원이 고르지 않고 서버가 기본 일과로 계산합니다.
// - 저장 전에 건강 프로필이 없으면(is_registered: false) 입력 팝업: [프로필 입력하기] / [건너뛰고 저장] (와이어프레임 화면 연결)
//   입력하기를 고르면 이 화면 위에 E-2와 같은 폼을 띄워서, 적어 둔 약이 사라지지 않게 합니다.

interface DraftDose {
  timing: DoseTiming;
  meal: Meal | null;
  offset: string; // 식전·식후 n분 (0~120)
}

// 입력 중인 약 한 장. 서버로 보내는 모양(DrugInput)과 따로 두는 이유:
// 입력칸은 글자(예: 용량 "1.", 일수 "")라 중간 상태가 숫자가 아닐 수 있습니다. 보낼 때 toInput()에서 숫자로 바꿉니다.
interface DraftDrug {
  key: number; // 약 카드를 지우거나 추가해도 React가 카드를 헷갈리지 않게 쓰는 고유 번호(배열 순서 index는 지우면 바뀜)
  drug: PickedDrug | null;
  amount: string;
  unit: string;
  asNeeded: boolean;
  times: number | null; // 1~4, 필요시 약은 하루 최대 횟수
  doses: DraftDose[];
  startDate: string;
  totalDays: string;
}

const afterMeal = (meal: Meal): DraftDose => ({ timing: "after_meal", meal, offset: "30" });

/** 1일 횟수에 맞춰 회차 조건 미리 채우기: 1회 아침, 2회 아침·저녁, 3회 아침·점심·저녁, 4회 + 취침 전
 *  직접 입력은 끼니를 다 정해서 보내야 '복용 조건 확인 필요'가 생기지 않습니다(와이어프레임 B-1-3, 명세 4장).
 *  기본값은 가장 흔한 식후 30분이고, 회원이 회차 칸에서 바꿀 수 있습니다. */
function defaultDoses(times: number): DraftDose[] {
  const meals: Meal[][] = [[], ["breakfast"], ["breakfast", "dinner"], ["breakfast", "lunch", "dinner"]];
  if (times === 4) return [...meals[3].map(afterMeal), { timing: "bedtime", meal: null, offset: "" }];
  return meals[times].map(afterMeal);
}

let nextKey = 1;
/** today: 시작일 기본값(회원 일과 기준 오늘) */
const newDrug = (today: string): DraftDrug => ({
  key: nextKey++,
  drug: null,
  amount: "1",
  unit: "정",
  asNeeded: false,
  times: null,
  doses: [],
  startDate: today,
  totalDays: "",
});

function addDays(ymd: string, days: number): string {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** 화면에서 먼저 막는 검사 (명세 4장 POST /prescriptions 표와 같은 규칙). 키는 칸 이름
 *  서버도 같은 검사를 하지만, 화면에서 먼저 막으면 [등록 완료]를 누르기 전에 바로 알려 줄 수 있습니다.
 *  규칙을 바꿀 때는 서버(validate_drug_input)와 같이 바꿔야 합니다. */
function validate(d: DraftDrug, today: string): Record<string, string> {
  const e: Record<string, string> = {};
  if (!d.drug) e.drug = "약을 골라 주세요";
  const amountError = doseAmountError(d.amount);
  if (amountError) e.amount = amountError;
  if (!d.unit) e.unit = "단위를 골라 주세요";
  if (!d.times) e.times = d.asNeeded ? "하루 최대 횟수를 골라 주세요" : "하루 몇 번 먹는지 골라 주세요";
  const total = Number(d.totalDays);
  if (!/^\d+$/.test(d.totalDays) || total < 1 || total > 365) e.totalDays = "1~365일로 입력해 주세요";
  if (!isValidDate(d.startDate)) e.startDate = "시작일을 다시 확인해 주세요";
  else if (!e.totalDays && addDays(d.startDate, total - 1) < today) e.startDate = "이미 끝난 기간이에요. 시작일이나 일수를 확인해 주세요";
  if (!d.asNeeded) {
    const meals = new Set<Meal>();
    let hasBedtime = false;
    d.doses.forEach((dose, i) => {
      if (dose.timing === "bedtime") {
        if (hasBedtime) e[`timing${i}`] = "취침 전은 한 번만 고를 수 있어요";
        hasBedtime = true;
        return;
      }
      if (!dose.meal) e[`meal${i}`] = "끼니를 골라 주세요";
      else if (meals.has(dose.meal)) e[`meal${i}`] = "같은 끼니가 두 번 있어요";
      else meals.add(dose.meal);
      if (!/^\d+$/.test(dose.offset) || Number(dose.offset) > 120) e[`offset${i}`] = "0~120분으로 입력해 주세요";
    });
  }
  return e;
}

/** 입력 중인 약 → 서버 요청 모양(명세 4장). validate()를 통과한 뒤에만 불러서 drug!·times!는 비어 있지 않습니다. */
function toInput(d: DraftDrug): DrugInput {
  const amount = Number(d.amount); // 직접 입력은 숫자 하나라 min = max
  return {
    drug_id: d.drug!.drug_id,
    drug_name: d.drug!.drug_name,
    dose_per_time: { text: "", min: amount, max: amount, unit: d.unit, parsed: true }, // text는 서버가 채움(예: 1정)
    times_per_day: d.times!,
    total_days: Number(d.totalDays),
    dosage: {
      parsed_by: "user",
      as_needed: d.asNeeded,
      doses: d.asNeeded
        ? []
        : d.doses.map((x, i) => ({ // 취침 전은 끼니·분이 없어서 null로 보냄 (서버 검사)
            dose_no: i + 1,
            timing: x.timing,
            meal: x.timing === "bedtime" ? null : x.meal,
            offset_min: x.timing === "bedtime" ? null : Number(x.offset),
          })),
      cycle: { type: "daily", start_date: d.startDate },
    },
  };
}

export default function ManualEntryPage() {
  const navigate = useNavigate();
  const today = useRoutineToday();
  const [drugs, setDrugs] = useState<DraftDrug[]>(() => [newDrug(today)]);
  // 회원 일과를 받아 오늘이 바뀌면(경계 근처), 기본값 그대로인 시작일도 따라 바꿈
  const [defaultDay, setDefaultDay] = useState(today);
  if (defaultDay !== today) {
    setDefaultDay(today);
    setDrugs((list) => list.map((d) => (d.startDate === defaultDay ? { ...d, startDate: today } : d)));
  }
  const [saving, setSaving] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<number, string[]>>({});
  const [profileStep, setProfileStep, profileTrigger] = useProfilePrompt(); // 저장 전 건강 프로필 팝업
  const [scrollKey, setScrollKey] = useState<number | null>(null); // 방금 추가한 약 카드로 스크롤

  // [+ 약 추가하기]로 생긴 카드를 헤더 바로 아래로 올려서, 아래 고정 버튼에 가리지 않게
  useEffect(() => {
    if (scrollKey === null) return;
    // key는 매번 새 번호(nextKey++)라 null로 되돌리지 않아도 같은 카드로 다시 스크롤하지 않음
    document.getElementById(`drug-${scrollKey}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [scrollKey]);

  const { me, startKakao } = useAuth();
  // 데모 전체 하루 AI 상한(429 DEMO_CLOSED, USER-014): 서버 문구 + [카카오로 시작하기]
  const [demoClosed, setDemoClosed] = useState("");

  const errors = drugs.map((d) => validate(d, today));
  const canSubmit = !saving && drugs.length <= 20 && errors.every((e) => Object.keys(e).length === 0);
  // 버튼이 꺼진 이유를 한 줄로 보여 줍니다 (첫 번째로 걸린 약·칸)
  const blockIndex = errors.findIndex((e) => Object.keys(e).length > 0);
  const blockReason = blockIndex >= 0 ? `약 ${blockIndex + 1}: ${Object.values(errors[blockIndex])[0]}` : "";

  const focusBlockedField = () => {
    if (blockIndex < 0) return;
    const card = document.getElementById(`drug-${drugs[blockIndex].key}`);
    const field = card?.querySelector(`[data-field="${Object.keys(errors[blockIndex])[0]}"]`);
    const target = field?.querySelector<HTMLElement>('input, button[aria-pressed="true"]') ?? field?.querySelector("button");
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "center" });
  };

  const update = (key: number, patch: Partial<DraftDrug>) =>
    setDrugs((list) => list.map((d) => (d.key === key ? { ...d, ...patch } : d)));

  /** [등록 완료]: 건강 프로필이 없으면 먼저 묻고, 있으면 바로 저장 */
  const onSubmitClick = async () => {
    if (!canSubmit) return;
    setSaving(true);
    if (await needsProfilePrompt()) {
      setSaving(false);
      setProfileStep("ask");
      return;
    }
    await submit();
  };

  const submit = async () => {
    // 저장 중 앞으로 가기로 건강 프로필 창을 다시 열어도 중복 등록하지 않는다.
    if (!canSubmit) return;
    setProfileStep(null);
    setSaving(true);
    setServerErrors({});
    try {
      await createManualPrescription({ drugs: drugs.map(toInput) });
      void navigate("/", { replace: true }); // 홈에서 약통 반영 + 가이드 생성 안내(generating_guides)
    } catch (e) {
      if (e instanceof ApiError && e.fields) {
        // 제출 당시 순번을 카드 고유 번호에 연결해 앞의 약을 삭제해도 오류가 따라가게 한다.
        const fields = e.fields;
        setServerErrors(Object.fromEntries(drugs.map((d, i) => [d.key, pickServerErrors(fields, i)])));
      } else if (e instanceof ApiError && e.code === "DEMO_CLOSED") setDemoClosed(e.message);
      else alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="px-4 pt-2 max-lg:pb-44 [[data-manual-keyboard]_&]:pb-0 lg:split-layout">
      <div className="lg:sticky-summary rounded-3xl bg-olive-soft p-4">
        <h2 className="hidden text-xl font-extrabold text-olive-ink lg:block">입력 중인 약 {drugs.length}개</h2>
        <p className="break-keep text-base text-olive-ink lg:mt-2">약을 검색해서 하나씩 추가해 주세요. 복용 시각은 기본 일과로 계산해요.</p>
        <ol className="mt-4 hidden space-y-2 lg:block">
          {drugs.map((d, i) => (
            <li key={d.key}>
              <button
                type="button"
                className="tap w-full rounded-2xl bg-white p-4 text-left font-bold text-olive-ink shadow-card hover:bg-leaf-soft [overflow-wrap:anywhere]"
                onClick={() => document.getElementById(`drug-${d.key}`)?.scrollIntoView({ block: "start" })}
              >
                {i + 1}. {d.drug?.drug_name ?? "약 이름 검색하기"}
              </button>
            </li>
          ))}
        </ol>
      </div>
      <fieldset disabled={saving || profileStep !== null} className="min-w-0 lg:[&>section:first-child]:mt-0">
        {drugs.map((d, i) => (
          <DrugCard
            key={d.key}
            index={i}
            draft={d}
            errors={errors[i]}
            serverErrors={serverErrors[d.key] ?? []}
            canRemove={drugs.length > 1}
            onChange={(patch) => update(d.key, patch)}
            onRemove={() => setDrugs((list) => list.filter((x) => x.key !== d.key))}
          />
        ))}

        {drugs.length < 20 && (
          <button
            type="button"
            onClick={() => {
              const added = newDrug(today);
              setDrugs((list) => [...list, added]);
              setScrollKey(added.key);
            }}
            className="tap mt-6 w-full rounded-2xl border-2 border-dashed border-olive-line bg-white py-4 text-lg font-bold text-olive-ink shadow-card enabled:hover:border-olive enabled:hover:bg-leaf-soft disabled:opacity-50"
          >
            + 약 추가하기
          </button>
        )}

        <div className="max-lg:app-bar [[data-manual-keyboard]_&]:static [[data-manual-keyboard]_&]:w-full [[data-manual-keyboard]_&]:translate-x-0 bg-cream max-lg:px-4 lg:sticky lg:bottom-0 pt-4 pb-[max(16px,env(safe-area-inset-bottom))]">
          {demoClosed && <DemoKakaoNotice className="mb-2" message={demoClosed} onStart={startKakao} />}
          {blockReason && !saving && (
            <button
              type="button"
              onClick={focusBlockedField}
              className="tap mb-2 w-full rounded-xl px-2 text-base break-keep text-olive-ink underline underline-offset-4 hover:bg-leaf-soft"
            >
              {blockReason}
            </button>
          )}
          <button
            ref={profileTrigger} onClick={onSubmitClick}
            disabled={!canSubmit}
            className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold"
          >
            {saving ? "등록 중…" : `등록 완료 (${drugs.length}개)`}
          </button>
        </div>

      </fieldset>
      <ProfilePrompt step={profileStep} onStep={setProfileStep} onContinue={() => void submit()} isFemale={me?.gender === "female"} />
    </div>
  );
}

/** 서버 422 fields 중 이 약(drugs[i]...) 것만, 경로 앞부분을 떼고 돌려줍니다 */
// 서버 422의 fields 키는 입력 경로: "drugs[0].total_days", "drugs[1].dosage.doses[0].meal"
// 칸마다 정확히 붙이기보다 약 카드 단위로 모아서 보여 줍니다(화면 검사를 통과한 뒤라 서버 에러는 드뭅니다).
function pickServerErrors(all: Record<string, string>, index: number): string[] {
  const prefix = `drugs[${index}]`;
  return Object.entries(all)
    .filter(([k]) => k === prefix || k.startsWith(`${prefix}.`))
    .map(([, v]) => v);
}

interface DrugCardProps {
  index: number;
  draft: DraftDrug;
  errors: Record<string, string>;
  serverErrors: string[];
  canRemove: boolean;
  onChange: (patch: Partial<DraftDrug>) => void;
  onRemove: () => void;
}

function DrugCard({ index, draft: d, errors, serverErrors, canRemove, onChange, onRemove }: DrugCardProps) {
  // 너비는 칸마다 따로 줍니다(w-full과 w-20을 같이 쓰면 w-full이 이겨서 칸이 늘어남)
  const base = "tap rounded-xl border-[1.5px] border-olive-line bg-white px-2 text-lg tabular-nums focus:border-olive";
  const field = `${base} w-full`;
  const err = (msg?: string) => (msg ? <p className="mt-2 rounded-xl bg-error-soft p-2 text-base text-error">{msg}</p> : null);
  const chip = (on: boolean) =>
    `tap rounded-xl border-[1.5px] px-1 font-semibold ${on ? "border-olive bg-olive text-white" : "border-olive-line bg-white text-ink hover:bg-leaf-soft"}`;

  const setDose = (i: number, patch: Partial<DraftDose>) =>
    onChange({ doses: d.doses.map((x, j) => (j === i ? { ...x, ...patch } : x)) });

  return (
    <section id={`drug-${d.key}`} className="mt-6 scroll-mt-16 rounded-3xl bg-white p-4 shadow-card">
      <div className="flex items-center justify-between">
        <h2 className="text-xl font-extrabold text-olive-ink">약 {index + 1}</h2>
        {canRemove && (
          <button type="button" onClick={onRemove} className="tap rounded-xl bg-error-soft px-4 font-bold text-error">
            삭제
          </button>
        )}
      </div>

      {/* 약 고르기 */}
      <div data-field="drug" className="mt-2">
        {d.drug ? (
          <div className="flex items-center justify-between gap-2 rounded-2xl bg-leaf-soft p-4">
            <div className="min-w-0 [overflow-wrap:anywhere]">
              <p className="text-lg font-bold text-olive-ink">
                {d.drug.drug_name}
                {/* 상품명에 성분명이 이미 들어 있으면 따로 붙이지 않음 */}
                {extraIngredient(d.drug.drug_name, d.drug.ingredient_name) && (
                  <span className="font-normal text-ink-sub"> ({d.drug.ingredient_name})</span>
                )}
              </p>
              {d.drug.drug_id === null && <p className="mt-1 text-base text-sun-ink">이 약은 안내 정보가 없어요</p>}
            </div>
            <button type="button" onClick={() => onChange({ drug: null })} className="tap shrink-0 rounded-xl bg-white px-2 font-bold text-olive-ink shadow-card">
              바꾸기
            </button>
          </div>
        ) : (
          <DrugSearch onPick={(drug) => onChange({ drug })} />
        )}
      </div>

      {/* 1회 용량 */}
      <div data-field="amount" className="mt-6">
        <span className="mb-2 block text-[17px] font-bold">1회 용량</span>
        <div className="grid gap-2 sm:grid-cols-[6rem_1fr]">
          <input
            className={`${field} min-w-0 text-center`}
            inputMode="decimal"
            value={d.amount}
            onChange={(e) => onChange({ amount: e.target.value.trim() })}
            aria-label="1회 용량"
          />
          <div data-field="unit" className="grid grid-cols-5 gap-2 max-[351px]:grid-cols-3">
            {DOSE_UNITS.map((u) => (
              <button key={u} type="button" className={chip(d.unit === u)} aria-pressed={d.unit === u} onClick={() => onChange({ unit: u })}>
                {u}
              </button>
            ))}
          </div>
        </div>
        {d.amount && err(errors.amount)}
      </div>

      {/* 필요시 */}
      <label className="tap mt-6 flex items-center justify-between gap-2 rounded-2xl bg-cream p-4 has-checked:bg-olive-soft">
        <span className="text-balance break-keep font-bold">필요할 때만 먹는 약이에요</span>
        <input
          type="checkbox"
          className="size-6 shrink-0 accent-olive"
          checked={d.asNeeded}
          onChange={(e) => onChange({ asNeeded: e.target.checked })}
        />
      </label>

      {/* 1일 횟수 */}
      <div data-field="times" className="mt-6">
        <span className="mb-2 block text-[17px] font-bold">{d.asNeeded ? "하루 최대 횟수" : "1일 복용 횟수"}</span>
        <div className="grid grid-cols-4 gap-2">
          {[1, 2, 3, 4].map((n) => (
            <button
              key={n}
              type="button"
              className={chip(d.times === n)}
              aria-pressed={d.times === n}
              onClick={() => {
                if (d.times === n) return;
                onChange({ times: n, doses: defaultDoses(n) });
              }}
            >
              {n}회
            </button>
          ))}
        </div>
      </div>

      {/* 회차별 복용 조건 */}
      {!d.asNeeded && d.times && (
        <div className="mt-6">
          <span className="mb-2 block text-[17px] font-bold">회차별 복용 조건</span>
          {d.doses.map((dose, i) => (
            <div key={i} className="mt-2 rounded-2xl bg-cream p-4">
              <p className="mb-2 font-bold text-olive-ink">{i + 1}회차</p>
              {dose.timing !== "bedtime" && (
                <div data-field={`meal${i}`} className="mb-2 grid grid-cols-3 gap-2">
                  {MEAL_OPTIONS.map((m) => (
                    <button key={m.value} type="button" className={chip(dose.meal === m.value)} aria-pressed={dose.meal === m.value} onClick={() => setDose(i, { meal: m.value })}>
                      {m.label}
                    </button>
                  ))}
                </div>
              )}
              <div data-field={`timing${i}`} className="grid grid-cols-3 gap-2">
                {DOSE_TIMING_OPTIONS.map((t) => (
                  <button
                    key={t.value}
                    type="button"
                    className={chip(dose.timing === t.value)}
                    aria-pressed={dose.timing === t.value}
                    onClick={() =>
                      setDose(i, t.value === "bedtime" ? { timing: t.value, meal: null, offset: "" } : { timing: t.value, offset: dose.offset || "30" })
                    }
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              {dose.timing !== "bedtime" && (
                <div data-field={`offset${i}`} className="mt-2 grid grid-cols-3 items-center gap-2">
                  <input
                    className={`${base} w-full min-w-0 text-center`}
                    inputMode="numeric"
                    value={dose.offset}
                    onChange={(e) => setDose(i, { offset: e.target.value.trim() })}
                    aria-label={`${i + 1}회차 몇 분`}
                  />
                  <span>분</span>
                </div>
              )}
              {err(errors[`meal${i}`] ?? errors[`timing${i}`] ?? errors[`offset${i}`])}
            </div>
          ))}
        </div>
      )}

      {/* 기간 */}
      <div className="mt-6 grid gap-6 sm:grid-cols-2 sm:gap-4">
        <label data-field="startDate">
          <span className="mb-2 block text-[17px] font-bold">복용 시작일</span>
          <input className={field} type="date" value={d.startDate} onChange={(e) => onChange({ startDate: e.target.value })} />
        </label>
        <label data-field="totalDays">
          <span className="mb-2 block text-[17px] font-bold">총 복용 일수</span>
          <div className="flex items-center gap-2">
            <input
              className={`${field} min-w-0 text-center`}
              inputMode="numeric"
              value={d.totalDays}
              onChange={(e) => onChange({ totalDays: e.target.value.trim() })}
              placeholder="예: 7"
            />
            <span>일</span>
          </div>
        </label>
      </div>
      {err(errors.startDate)}
      {d.totalDays && err(errors.totalDays)}

      {serverErrors.length > 0 && (
        <ul className="mt-2 rounded-xl bg-error-soft p-4 text-base text-error">
          {serverErrors.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
