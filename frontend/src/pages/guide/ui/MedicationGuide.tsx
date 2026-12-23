import type { ReactNode } from "react";
import { MEAL_OPTIONS } from "@/shared/api/prescriptions";
import { FALLBACK_FIXED_TEXT } from "../api/constants";
import type { Check, HowToTake, MedicationDrug, MedicationGuide as Guide } from "../api/guide";
import CheckNotice from "./CheckNotice";
import Fold, { FOLD_OVER } from "./Fold";
import GuideFailed from "./GuideFailed";
import GuideProgress from "./GuideProgress";
import { VerifiedLegend, VerifiedMark } from "./VerifiedMark";

// D-2 복약 가이드 탭 (REQ-GUIDE-001, REQ-VERI-005·006, 명세 7-1 medication)
// 약마다 먹는 법 / 주의할 점 / 부작용·대처 / 병원에 가야 할 증상. 용량·횟수·일수·시각은 확정 처방 값 그대로입니다.

// 복약 가이드는 30~40초 걸려서 기다리는 동안 문구를 바꿔 보여 줍니다 (5주차 멘토링, 와이어프레임 D-2)
const WAIT_MESSAGES = [
  "식약처 자료를 살펴보고 있어요",
  "주의할 점을 정리하고 있어요",
  "부작용을 살펴보고 있어요",
  "쉬운 말로 다듬고 있어요",
];
const WAIT_HINT = "보통 30~40초 걸려요\n다른 화면을 보고 와도 계속 만들어요";

interface Props {
  guide: Guide;
  prescriptionId: number;
  onRetried: () => void;
}

export default function MedicationGuide({ guide, prescriptionId, onRetried }: Props) {
  switch (guide.status) {
    case "generating":
    case "verifying":
      return <GuideProgress status={guide.status} messages={WAIT_MESSAGES} hint={WAIT_HINT} />;
    case "completed":
    case "completed_with_replacements":
      return (
        <div className="space-y-6">
          {guide.content.drugs.some(hasVerified) && <VerifiedLegend />}
          {guide.content.drugs.map((d) => (
            <DrugCard key={d.prescription_item_id} drug={d} />
          ))}
        </div>
      );
    case "failed":
      return <GuideFailed prescriptionId={prescriptionId} fallbackDrugs={guide.fallback?.drugs} onRetried={onRetried} />;
  }
}

/** 원문과 맞춰 본 문장이 하나도 없으면 체크 설명도 숨깁니다(대조에 실패하면 표시 없이 옴, 명세 6-6) */
function hasVerified(drug: MedicationDrug): boolean {
  return [...drug.cautions, ...drug.side_effects, ...drug.see_doctor_if].some((item) => item.check === "verified");
}

function DrugCard({ drug }: { drug: MedicationDrug }) {
  return (
    <article className="rounded-2xl bg-white p-4 shadow-sm">
      <h2 className="text-xl font-bold">{drug.drug_name}</h2>
      <section className="mt-2">
        <h3 className="font-bold">먹는 법</h3>
        <HowToTakeText how={drug.how_to_take} />
      </section>
      {drug.has_public_data ? (
        <>
          <ItemSection title="주의할 점" items={drug.cautions} replacedText={(c) => c.text} render={(c) => <ItemText text={c.text} check={c.check} />} />
          <ItemSection
            title="부작용·대처"
            items={drug.side_effects}
            replacedText={(s) => s.symptom}
            render={(s) => (
              <>
                {/* 서버가 원문과 맞춰 보는 것은 증상뿐이라(명세 6-6) 체크는 대처가 아니라 증상 끝에 붙습니다 */}
                {s.check === "fallback" ? (
                  <ItemText text={s.symptom} check={s.check} />
                ) : (
                  <span className="font-bold"><ItemText text={s.symptom} check={s.check} /></span>
                )}
                <span className="block text-ink-sub">{s.what_to_do}</span>
              </>
            )}
          />
          <ItemSection title="병원에 가야 할 증상" items={drug.see_doctor_if} replacedText={(h) => h.text} render={(h) => <ItemText text={h.text} check={h.check} />} />
        </>
      ) : (
        <p className="mt-2 rounded-xl bg-[#faf6ee] px-4 py-4 text-center text-ink-sub">이 약은 안내 정보가 없어요</p>
      )}
    </article>
  );
}

/**
 * 필요시 약(as_needed)은 시각이 원래 없어서 '복용 시간 확인 필요' 대신 '필요할 때 복용'(홈 영역 이름과 같음)을 보이고,
 * times_per_day는 하루 최대 횟수로 씁니다(12/09 회의 안건 5, #190 리뷰)
 * 오늘 일과에서 먹지 않는 끼니의 회차(skipped_meals)는 홈과 같은 약사·의사 확인 안내를 보입니다(명세 7-1, #334 리뷰)
 * 일부 회차만 시각을 모르면(unconfirmed_dose_nos) 몇 회차인지 함께 보입니다(명세 7-1, #359 리뷰)
 */
function HowToTakeText({ how }: { how: HowToTake }) {
  const summary = [
    how.dose_per_time.text,
    how.times_per_day !== null && (how.as_needed ? `하루 최대 ${how.times_per_day}회` : `하루 ${how.times_per_day}회`),
    how.total_days !== null && `${how.total_days}일`,
  ].filter(Boolean);
  const when = how.as_needed ? "필요할 때 복용" : how.dose_times.join(" · ");
  const skipped = MEAL_OPTIONS.filter((m) => how.skipped_meals.includes(m.value)).map((m) => m.label);
  const unconfirmed = how.unconfirmed_dose_nos;
  const partlyKnown = unconfirmed.length > 0 && (how.dose_times.length > 0 || skipped.length > 0);
  const needsCheck = !how.as_needed && (how.dose_times.length === 0 || unconfirmed.length > 0);
  return (
    <div className="mt-2 rounded-xl bg-[#faf6ee] px-4 py-4">
      <p className="font-bold">{summary.join(" · ")}</p>
      {when && <p className="text-[15px] text-ink-sub">{when}</p>}
      {needsCheck && (
        <p className="text-[15px] text-sun-ink">{partlyKnown && `${unconfirmed.join("·")}회차 `}복용 시간 확인 필요</p>
      )}
      {skipped.length > 0 && (
        <p className="text-[15px] text-sun-ink">
          {skipped.join("·")}을 드시지 않는 일과라 복용 시간을 정하지 못했어요. 약사·의사에게 복용 시간을 확인해 주세요
        </p>
      )}
      <p className="mt-2 text-[15px] leading-7">{how.easy_text}</p>
    </div>
  );
}

/**
 * 검증에 걸려 공공데이터 원문으로 바뀐 문장(check: fallback)은 여러 줄이고 최대 3000자라(#189 apply_fallbacks)
 * 줄바꿈을 살리고, 길면 접어 둡니다. LLM이 쓴 문장은 그대로 표시합니다.
 * 원문과 맞춰 본 문장(check: verified)은 끝에 작은 체크를 붙입니다.
 * 원문으로 바뀐 문장은 아래에 '원문 그대로' 표시가 붙습니다.
 * 원문이 없어 고정 문구로 바뀐 문장은 아래 '확인이 필요해요' 표시와 같아서 숨깁니다(같은 문장 두 번 방지).
 */
function ItemText({ text, check }: { text: string; check: Check }) {
  if (check === "verified") return <>{text}<VerifiedMark /></>;
  if (check !== "fallback") return <>{text}</>;
  if (text === FALLBACK_FIXED_TEXT) return null;
  if (text.length <= FOLD_OVER) return <span className="whitespace-pre-line">{text}</span>;
  return (
    <Fold inList summary={<span className="text-[15px] font-bold">공공데이터 원문 보기</span>}>
      {text}
    </Fold>
  );
}

/**
 * 목록이 비면 칸을 숨깁니다. 검증에 걸린 항목(check: fallback)은 바뀐 문장(replacedText)이
 * 공공데이터 원문이면 '원문 그대로', 고정 문구면 '확인이 필요해요' 표시
 */
function ItemSection<T extends { item_id: string; check: Check }>({
  title,
  items,
  replacedText,
  render,
}: {
  title: string;
  items: T[];
  replacedText: (item: T) => string;
  render: (item: T) => ReactNode;
}) {
  if (items.length === 0) return null;
  return (
    <section className="mt-6 border-t border-line pt-4">
      <h3 className="font-bold">{title}</h3>
      <ul className="mt-2 space-y-2">
        {items.map((item) => (
          <li key={item.item_id} className="flex gap-2 text-[15px] leading-7">
            <span aria-hidden className="text-ink-sub">•</span>
            <div>
              {render(item)}
              {item.check === "fallback" && <CheckNotice original={replacedText(item) !== FALLBACK_FIXED_TEXT} />}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
