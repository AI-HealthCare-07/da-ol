import { useState } from "react";
import { useNavigate } from "react-router";
import { ApiError } from "@/shared/api/client";
import {
  createManualPrescription,
  type DoseTiming,
  type DrugInput,
  type Meal,
} from "@/shared/api/prescriptions";
import { isValidDate, todayKST } from "@/shared/lib/date";
import DrugSearch, { type PickedDrug } from "./DrugSearch";

// B-1-3 직접 입력 (REQ-MED-001 1차 축소 범위, 명세 4장 POST /prescriptions, 와이어프레임 B-1-3)
// - 약 여러 개를 한 처방으로 한 번에 저장합니다. 병원명·메모는 2차.
// - 1일 횟수를 고르면 회차 조건을 미리 채워서 '복용 조건 확인 필요'가 생기지 않게 합니다.
// - 복용 시각은 회원이 고르지 않고 서버가 기본 일과로 계산합니다.
// TODO(#126 머지 후): 저장 전에 건강 프로필이 없으면(is_registered: false) 입력 팝업

const UNITS = ["정", "캡슐", "포", "mg", "mL"];
const MEALS: { value: Meal; label: string }[] = [
  { value: "breakfast", label: "아침" },
  { value: "lunch", label: "점심" },
  { value: "dinner", label: "저녁" },
];
const TIMINGS: { value: DoseTiming; label: string }[] = [
  { value: "after_meal", label: "식후" },
  { value: "before_meal", label: "식전" },
  { value: "bedtime", label: "취침 전" },
];

interface DraftDose {
  timing: DoseTiming;
  meal: Meal | null;
  offset: string; // 식전·식후 n분 (0~120)
}

interface DraftDrug {
  key: number;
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

/** 1일 횟수에 맞춰 회차 조건 미리 채우기: 1회 아침, 2회 아침·저녁, 3회 아침·점심·저녁, 4회 + 취침 전 */
function defaultDoses(times: number): DraftDose[] {
  const meals: Meal[][] = [[], ["breakfast"], ["breakfast", "dinner"], ["breakfast", "lunch", "dinner"]];
  if (times === 4) return [...meals[3].map(afterMeal), { timing: "bedtime", meal: null, offset: "" }];
  return meals[times].map(afterMeal);
}

let nextKey = 1;
const newDrug = (): DraftDrug => ({
  key: nextKey++,
  drug: null,
  amount: "1",
  unit: "정",
  asNeeded: false,
  times: null,
  doses: [],
  startDate: todayKST(),
  totalDays: "",
});

function addDays(ymd: string, days: number): string {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** 화면에서 먼저 막는 검사 (명세 4장 POST /prescriptions 표와 같은 규칙). 키는 칸 이름 */
function validate(d: DraftDrug, today: string): Record<string, string> {
  const e: Record<string, string> = {};
  if (!d.drug) e.drug = "약을 골라 주세요";
  if (!/^\d+(\.\d{1,3})?$/.test(d.amount) || Number(d.amount) <= 0) e.amount = "0보다 큰 숫자로, 소수 셋째 자리까지 입력해 주세요";
  if (!d.unit) e.unit = "단위를 골라 주세요";
  if (!d.times) e.times = d.asNeeded ? "하루 최대 횟수를 골라 주세요" : "하루 몇 번 먹는지 골라 주세요";
  const total = Number(d.totalDays);
  if (!/^\d+$/.test(d.totalDays) || total < 1 || total > 365) e.totalDays = "1~365일로 입력해 주세요";
  if (!isValidDate(d.startDate)) e.startDate = "시작일을 다시 확인해 주세요";
  else if (!e.totalDays && addDays(d.startDate, total - 1) < today) e.startDate = "이미 끝난 기간이에요. 시작일이나 일수를 확인해 주세요";
  if (!d.asNeeded) {
    d.doses.forEach((dose, i) => {
      if (dose.timing === "bedtime") return;
      if (!dose.meal) e[`dose${i}`] = "끼니를 골라 주세요";
      else if (!/^\d+$/.test(dose.offset) || Number(dose.offset) > 120) e[`dose${i}`] = "0~120분으로 입력해 주세요";
    });
    const meals = d.doses.filter((x) => x.timing !== "bedtime" && x.meal).map((x) => x.meal);
    if (new Set(meals).size !== meals.length) e.doses = "같은 끼니가 두 번 있어요";
    if (d.doses.filter((x) => x.timing === "bedtime").length > 1) e.doses = "취침 전은 한 번만 고를 수 있어요";
  }
  return e;
}

function toInput(d: DraftDrug): DrugInput {
  const amount = Number(d.amount);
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
        : d.doses.map((x, i) => ({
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
  const today = todayKST();
  const [drugs, setDrugs] = useState<DraftDrug[]>([newDrug()]);
  const [saving, setSaving] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});

  const errors = drugs.map((d) => validate(d, today));
  const canSubmit = !saving && drugs.length <= 20 && errors.every((e) => Object.keys(e).length === 0);
  // 버튼이 꺼진 이유를 한 줄로 보여 줍니다 (첫 번째로 걸린 약·칸)
  const blockIndex = errors.findIndex((e) => Object.keys(e).length > 0);
  const blockReason = blockIndex >= 0 ? `약 ${blockIndex + 1}: ${Object.values(errors[blockIndex])[0]}` : "";

  const update = (key: number, patch: Partial<DraftDrug>) =>
    setDrugs((list) => list.map((d) => (d.key === key ? { ...d, ...patch } : d)));

  const submit = async () => {
    if (!canSubmit) return;
    setSaving(true);
    setServerErrors({});
    try {
      await createManualPrescription({ drugs: drugs.map(toInput) });
      void navigate("/", { replace: true }); // 홈에서 약통 반영 + 가이드 생성 안내(generating_guides)
    } catch (e) {
      if (e instanceof ApiError && e.fields) setServerErrors(e.fields);
      else alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="px-5 pt-2 pb-32">
      <p className="text-ink-sub">약을 검색해서 하나씩 추가해 주세요. 복용 시각은 기본 일과로 계산해요.</p>

      {drugs.map((d, i) => (
        <DrugCard
          key={d.key}
          index={i}
          draft={d}
          errors={errors[i]}
          serverErrors={pickServerErrors(serverErrors, i)}
          canRemove={drugs.length > 1}
          onChange={(patch) => update(d.key, patch)}
          onRemove={() => setDrugs((list) => list.filter((x) => x.key !== d.key))}
        />
      ))}

      {drugs.length < 20 && (
        <button
          type="button"
          onClick={() => setDrugs((list) => [...list, newDrug()])}
          className="tap mt-4 w-full rounded-2xl border-[1.5px] border-dashed border-leaf py-3 text-lg font-bold text-leaf"
        >
          + 약 추가하기
        </button>
      )}

      <div className="fixed bottom-0 left-1/2 w-full max-w-[480px] -translate-x-1/2 bg-cream px-5 pt-3 pb-[max(16px,env(safe-area-inset-bottom))]">
        {blockReason && !saving && <p className="mb-2 text-center text-[15px] text-ink-sub">{blockReason}</p>}
        <button
          onClick={submit}
          disabled={!canSubmit}
          className="tap w-full rounded-2xl bg-leaf py-4 text-lg font-bold text-white disabled:bg-[#cfd8c8]"
        >
          {saving ? "등록 중…" : `등록 완료 (${drugs.length}개)`}
        </button>
      </div>
    </div>
  );
}

/** 서버 422 fields 중 이 약(drugs[i]...) 것만, 경로 앞부분을 떼고 돌려줍니다 */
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
  const base = "tap rounded-xl border-[1.5px] border-line bg-white px-3 text-lg outline-none focus:border-leaf";
  const field = `${base} w-full`;
  const err = (msg?: string) => (msg ? <p className="mt-1.5 text-[15px] text-[#c0502a]">{msg}</p> : null);
  const chip = (on: boolean) =>
    `tap rounded-xl border-[1.5px] px-3 ${on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`;

  const setDose = (i: number, patch: Partial<DraftDose>) =>
    onChange({ doses: d.doses.map((x, j) => (j === i ? { ...x, ...patch } : x)) });

  return (
    <section className="mt-5 rounded-2xl bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-bold">약 {index + 1}</h2>
        {canRemove && (
          <button type="button" onClick={onRemove} className="tap text-[15px] text-ink-sub underline">
            삭제
          </button>
        )}
      </div>

      {/* 약 고르기 */}
      <div className="mt-3">
        {d.drug ? (
          <div className="flex items-center justify-between rounded-xl bg-leaf-soft px-4 py-3">
            <div>
              <p className="font-bold">
                {d.drug.drug_name}
                {d.drug.ingredient_name && <span className="font-normal text-ink-sub"> ({d.drug.ingredient_name})</span>}
              </p>
              {d.drug.drug_id === null && <p className="text-[14px] text-sun-ink">이 약은 안내 정보가 없어요</p>}
            </div>
            <button type="button" onClick={() => onChange({ drug: null })} className="tap text-[15px] text-ink-sub underline">
              바꾸기
            </button>
          </div>
        ) : (
          <DrugSearch onPick={(drug) => onChange({ drug })} />
        )}
      </div>

      {/* 1회 용량 */}
      <div className="mt-5">
        <span className="mb-2 block font-bold">1회 용량</span>
        <div className="flex flex-wrap items-center gap-2">
          <input
            className={`${base} w-20 flex-none text-center`}
            inputMode="decimal"
            value={d.amount}
            onChange={(e) => onChange({ amount: e.target.value.trim() })}
            aria-label="1회 용량"
          />
          <div className="flex flex-wrap gap-2">
            {UNITS.map((u) => (
              <button key={u} type="button" className={chip(d.unit === u)} aria-pressed={d.unit === u} onClick={() => onChange({ unit: u })}>
                {u}
              </button>
            ))}
          </div>
        </div>
        {d.amount && err(errors.amount)}
      </div>

      {/* 필요시 */}
      <label className="mt-5 flex items-center justify-between">
        <span className="font-bold">필요할 때만 먹는 약이에요</span>
        <input
          type="checkbox"
          className="h-6 w-6 accent-[var(--color-leaf)]"
          checked={d.asNeeded}
          onChange={(e) => onChange({ asNeeded: e.target.checked })}
        />
      </label>

      {/* 1일 횟수 */}
      <div className="mt-5">
        <span className="mb-2 block font-bold">{d.asNeeded ? "하루 최대 횟수" : "1일 복용 횟수"}</span>
        <div className="grid grid-cols-4 gap-2">
          {[1, 2, 3, 4].map((n) => (
            <button
              key={n}
              type="button"
              className={chip(d.times === n)}
              aria-pressed={d.times === n}
              onClick={() => onChange({ times: n, doses: defaultDoses(n) })}
            >
              {n}회
            </button>
          ))}
        </div>
      </div>

      {/* 회차별 복용 조건 */}
      {!d.asNeeded && d.times && (
        <div className="mt-5">
          <span className="mb-2 block font-bold">회차별 복용 조건</span>
          {d.doses.map((dose, i) => (
            <div key={i} className="mt-2 rounded-xl border border-line p-3">
              <p className="mb-2 text-[15px] text-ink-sub">{i + 1}회차</p>
              <div className="flex flex-wrap gap-2">
                {TIMINGS.map((t) => (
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
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {MEALS.map((m) => (
                    <button key={m.value} type="button" className={chip(dose.meal === m.value)} aria-pressed={dose.meal === m.value} onClick={() => setDose(i, { meal: m.value })}>
                      {m.label}
                    </button>
                  ))}
                  <input
                    className={`${base} w-20 flex-none text-center`}
                    inputMode="numeric"
                    value={dose.offset}
                    onChange={(e) => setDose(i, { offset: e.target.value.trim() })}
                    aria-label={`${i + 1}회차 몇 분`}
                  />
                  <span>분</span>
                </div>
              )}
              {err(errors[`dose${i}`])}
            </div>
          ))}
          {err(errors.doses)}
        </div>
      )}

      {/* 기간 */}
      <div className="mt-5 grid grid-cols-2 gap-3">
        <label>
          <span className="mb-2 block font-bold">복용 시작일</span>
          <input className={field} type="date" value={d.startDate} onChange={(e) => onChange({ startDate: e.target.value })} />
        </label>
        <label>
          <span className="mb-2 block font-bold">총 복용 일수</span>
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
        <ul className="mt-3 rounded-xl bg-[#fbeee8] p-3 text-[15px] text-[#c0502a]">
          {serverErrors.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
