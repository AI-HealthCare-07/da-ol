import type { ReactNode } from "react";
import type { Check, HowToTake, MedicationDrug, MedicationGuide as Guide } from "../api/guide";
import Fold, { FOLD_OVER } from "./Fold";
import GuideFailed from "./GuideFailed";
import GuideProgress from "./GuideProgress";

// D-2 복약 가이드 탭 (REQ-GUIDE-001, REQ-VERI-005, 명세 7-1 medication)
// 약마다 먹는 법 / 주의할 점 / 부작용·대처 / 병원에 가야 할 증상. 용량·횟수·일수·시각은 확정 처방 값 그대로입니다.

interface Props {
  guide: Guide;
  prescriptionId: number;
  onRetried: () => void;
}

export default function MedicationGuide({ guide, prescriptionId, onRetried }: Props) {
  switch (guide.status) {
    case "generating":
    case "verifying":
      return <GuideProgress status={guide.status} />;
    case "completed":
    case "completed_with_replacements":
      return (
        <div className="space-y-4">
          {guide.content.drugs.map((d) => (
            <DrugCard key={d.prescription_item_id} drug={d} />
          ))}
        </div>
      );
    case "failed":
      return <GuideFailed prescriptionId={prescriptionId} fallbackDrugs={guide.fallback?.drugs} onRetried={onRetried} />;
  }
}

function DrugCard({ drug }: { drug: MedicationDrug }) {
  return (
    <article className="rounded-2xl bg-white p-4 shadow-sm">
      <h2 className="text-xl font-bold">{drug.drug_name}</h2>
      <section className="mt-3">
        <h3 className="font-bold">먹는 법</h3>
        <HowToTakeText how={drug.how_to_take} />
      </section>
      {drug.has_public_data ? (
        <>
          <ItemSection title="주의할 점" items={drug.cautions} render={(c) => <ItemText text={c.text} check={c.check} />} />
          <ItemSection
            title="부작용·대처"
            items={drug.side_effects}
            render={(s) => (
              <>
                {s.check === "fallback" ? <ItemText text={s.symptom} check={s.check} /> : <span className="font-bold">{s.symptom}</span>}
                <span className="block text-ink-sub">{s.what_to_do}</span>
              </>
            )}
          />
          <ItemSection title="병원에 가야 할 증상" items={drug.see_doctor_if} render={(h) => <ItemText text={h.text} check={h.check} />} />
        </>
      ) : (
        <p className="mt-3 rounded-xl bg-[#faf6ee] px-4 py-3 text-center text-ink-sub">이 약은 안내 정보가 없어요</p>
      )}
    </article>
  );
}

function HowToTakeText({ how }: { how: HowToTake }) {
  const summary = [
    how.dose_per_time.text,
    how.times_per_day !== null && `하루 ${how.times_per_day}회`,
    how.total_days !== null && `${how.total_days}일`,
  ].filter(Boolean);
  return (
    <div className="mt-1.5 rounded-xl bg-[#faf6ee] px-4 py-3">
      <p className="font-bold">{summary.join(" · ")}</p>
      <p className={`text-[15px] ${how.dose_times.length > 0 ? "text-ink-sub" : "text-sun-ink"}`}>
        {how.dose_times.length > 0 ? how.dose_times.join(" · ") : "복용 시간 확인 필요"}
      </p>
      <p className="mt-1.5 text-[15px] leading-7">{how.easy_text}</p>
    </div>
  );
}

/**
 * 검증에 걸려 공공데이터 원문으로 바뀐 문장(check: fallback)은 여러 줄이고 최대 3000자라(#189 apply_fallbacks)
 * 줄바꿈을 살리고, 길면 접어 둡니다. LLM이 쓴 문장은 그대로 표시합니다.
 */
function ItemText({ text, check }: { text: string; check: Check }) {
  if (check !== "fallback") return <>{text}</>;
  if (text.length <= FOLD_OVER) return <span className="whitespace-pre-line">{text}</span>;
  return (
    <Fold inList summary={<span className="text-[15px] font-bold">공공데이터 원문 보기</span>}>
      {text}
    </Fold>
  );
}

/** 목록이 비면 칸을 숨깁니다. 검증에 걸린 항목(check: fallback)은 '확인이 필요해요' 표시 */
function ItemSection<T extends { item_id: string; check: Check }>({
  title,
  items,
  render,
}: {
  title: string;
  items: T[];
  render: (item: T) => ReactNode;
}) {
  if (items.length === 0) return null;
  return (
    <section className="mt-4 border-t border-line pt-3">
      <h3 className="font-bold">{title}</h3>
      <ul className="mt-1.5 space-y-2.5">
        {items.map((item) => (
          <li key={item.item_id} className="flex gap-2 text-[15px] leading-7">
            <span aria-hidden className="text-ink-sub">•</span>
            <div>
              {render(item)}
              {item.check === "fallback" && (
                <p className="mt-1 text-[14px] text-sun-ink">
                  <strong className="mr-1.5 rounded-full bg-whitegold-light px-2 py-0.5">확인이 필요해요</strong>
                  이 부분은 의사·약사에게 확인해 주세요
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
