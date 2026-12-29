import { useId, useState } from "react";
import type { PrescriptionDetail } from "@/shared/api/prescriptions";

type Errors = Record<string, string>;

function Field({ label, drugName, name, errors, value, maxLength, type = "text" }: {
  label: string; drugName?: string; name: string; errors: Errors; value: string | null;
  maxLength?: number; type?: "text" | "date" | "days" | "memo";
}) {
  const id = useId();
  const error = errors[name];
  const [length, setLength] = useState(value?.length ?? 0);
  const props = {
    id, name, maxLength, defaultValue: value ?? "",
    "aria-invalid": !!error,
    "aria-describedby": [
      error ? id + "-error" : type === "days" && id + "-range",
      type === "memo" && id + "-count",
    ].filter(Boolean).join(" ") || undefined,
    className: "block min-h-12 w-full min-w-0 rounded-xl border border-olive-line bg-white px-3 py-2 font-normal text-ink aria-invalid:border-error",
  };
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <label htmlFor={id} className="font-bold">
          {drugName && <span className="sr-only">{drugName} </span>}{label}
        </label>
        {type === "memo" && (
          <span id={id + "-count"} className="text-base tabular-nums text-ink-sub">
            <span aria-hidden="true">{length}/{maxLength}</span>
            <span className="sr-only">최대 {maxLength}자 중 {length}자 입력</span>
          </span>
        )}
      </div>
      {type === "memo" ? <textarea {...props} rows={2} onChange={(event) => setLength(event.target.value.length)} />
        : <input
            {...props}
            type={type === "date" ? "date" : "text"}
            inputMode={type === "days" ? "numeric" : undefined}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.nativeEvent.isComposing) event.preventDefault();
            }}
          />}
      {type === "days" && !error && (
        <p id={id + "-range"} className="mt-1 text-base text-ink-sub">1~365일</p>
      )}
      {error && <p id={id + "-error"} className="mt-1 text-error [@media(max-height:440px)]:leading-tight">{error}</p>}
    </div>
  );
}

export function DrugName({ name }: { name: string }) {
  const suffix = name.match(/^(.+?)\s*(\([^()]+\))$/);
  return (
    <p className="text-balance break-keep wrap-anywhere">
      <strong>{suffix?.[1] ?? name}</strong>
      {suffix && <span className="block text-base text-ink-sub">{suffix[2]}</span>}
    </p>
  );
}

export default function PrescriptionEditor({ detail, errors }: { detail: PrescriptionDetail; errors: Errors }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <p className="break-keep text-ink-sub lg:col-span-2">
        병원명·처방일·메모는 선택 사항이에요. 칸을 비우고 저장하면 기존 내용이 지워져요.
      </p>
      <Field name="hospital_name" label="병원명" value={detail.hospital_name} maxLength={100} errors={errors} />
      <div>
        <Field name="prescribed_date" label="처방일" type="date" value={detail.prescribed_date} errors={errors} />
        <p className="mt-1 break-keep text-ink-sub">처방일을 바꿔도 복용 시작일은 그대로예요.</p>
      </div>
      <div className="lg:col-span-2">
        <Field name="memo" label="메모" type="memo" value={detail.memo} maxLength={500} errors={errors} />
      </div>
      <div className="lg:col-span-2">
        <h3 className="text-lg font-bold text-olive-ink">약별 복용 정보</h3>
        <p className="mt-1 break-keep text-ink-sub">처방전과 다르게 등록된 부분만 고쳐 주세요. 지난 복약 기록은 바뀌지 않아요.</p>
        <p className="mt-2 break-keep text-olive-ink">하루 복용 횟수를 바꾸거나 약을 <span className="whitespace-nowrap">추가·삭제하려면</span> 새 처방으로 등록해 주세요.</p>
      </div>
      {detail.items.map((item) => (
        <div key={item.prescription_item_id} className="rounded-2xl bg-cream p-4 lg:col-span-2" role="group" aria-label={item.drug_name}>
          <DrugName name={item.drug_name} />
          <p className="mt-1 flex flex-wrap gap-x-3 text-ink-sub">
            <span className="whitespace-nowrap">{item.start_date} 시작</span>
            <span className="whitespace-nowrap">{item.is_as_needed ? "필요시" : `하루 ${item.times_per_day}회`}</span>
          </p>
          <div className="mt-3 grid grid-cols-2 gap-3 max-[359px]:grid-cols-1">
            <Field name={`dose-${item.prescription_item_id}`} drugName={item.drug_name} label="1회 용량" value={item.dose_per_time.text} maxLength={50} errors={errors} />
            <Field name={`days-${item.prescription_item_id}`} drugName={item.drug_name} label="복용 일수" type="days" value={String(item.total_days)} errors={errors} />
          </div>
        </div>
      ))}
    </div>
  );
}
