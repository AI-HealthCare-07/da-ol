import type { ReactNode } from "react";
import type { Check, HowToTake, MedicationDrug, MedicationGuide as Guide } from "../api/guide";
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
        <>
          {guide.content.drugs.map((d) => (
            <DrugCard key={d.prescription_item_id} drug={d} />
          ))}
        </>
      );
    case "failed":
      return <GuideFailed prescriptionId={prescriptionId} fallbackDrugs={guide.fallback?.drugs} onRetried={onRetried} />;
  }
}

function DrugCard({ drug }: { drug: MedicationDrug }) {
  return (
    <article>
      <h2>{drug.drug_name}</h2>
      <section>
        <h3>먹는 법</h3>
        <HowToTakeText how={drug.how_to_take} />
      </section>
      {drug.has_public_data ? (
        <>
          <ItemSection title="주의할 점" items={drug.cautions} render={(c) => <p>{c.text}</p>} />
          <ItemSection
            title="부작용·대처"
            items={drug.side_effects}
            render={(s) => (
              <>
                <p>{s.symptom}</p>
                <p>{s.what_to_do}</p>
              </>
            )}
          />
          <ItemSection title="병원에 가야 할 증상" items={drug.see_doctor_if} render={(h) => <p>{h.text}</p>} />
        </>
      ) : (
        <p>이 약은 안내 정보가 없어요</p>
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
    <>
      <p>{summary.join(" · ")}</p>
      <p>{how.dose_times.length > 0 ? how.dose_times.join(", ") : "복용 시간 확인 필요"}</p>
      <p>{how.easy_text}</p>
    </>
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
    <section>
      <h3>{title}</h3>
      <ul>
        {items.map((item) => (
          <li key={item.item_id}>
            {render(item)}
            {item.check === "fallback" && (
              <p>
                <strong>확인이 필요해요</strong> 이 부분은 의사·약사에게 확인해 주세요
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
