import type { Done, LifestyleContent, LifestyleGuide as Guide, LifestyleItem } from "../api/guide";
import CheckNotice from "./CheckNotice";
import Fold from "./Fold";
import GuideFailed from "./GuideFailed";
import GuideProgress from "./GuideProgress";

// D-2 생활습관 가이드 탭 (REQ-GUIDE-002, 명세 7-1 lifestyle)
// 지금 먹는 약의 주의사항에서 건강 프로필에 맞는 줄을 고른 카드. 카드 하나 = 약 하나 × 주제 하나.
// 주제는 topics 순서(공통은 마지막), 주제 안의 카드 순서(금기 먼저 → 처방 약 순서)는 서버가 정합니다.

const EMPTY_TEXT: Record<Done<LifestyleContent>["status"], string> = {
  completed: "지금 드시는 약의 주의사항에는 해당하는 생활 항목이 없어요",
  completed_with_replacements: "자세한 생활 주의사항은 의사·약사에게 확인해 주세요", // 검사로 카드가 모두 빠진 경우
};

interface Props {
  guide: Guide;
  prescriptionId: number;
  onRetried: () => void;
}

export default function LifestyleGuide({ guide, prescriptionId, onRetried }: Props) {
  switch (guide.status) {
    case "generating":
    case "verifying":
      return <GuideProgress status={guide.status} />;
    case "completed":
    case "completed_with_replacements": {
      const { topics, items } = guide.content;
      if (items.length === 0) {
        return <p className="rounded-3xl bg-white px-4 py-6 text-center leading-7 break-keep text-ink-sub shadow-card">{EMPTY_TEXT[guide.status]}</p>;
      }
      const groups = topics
        .map((topic) => ({ topic, items: items.filter((i) => i.topic === topic) }))
        .filter((g) => g.items.length > 0);
      return (
        <div className="space-y-6">
          {groups.map((g) => (
            <section key={g.topic} className="rounded-3xl bg-white p-4 shadow-card">
              <h2 className="-mx-4 -mt-4 mb-4 rounded-t-3xl bg-olive-soft p-4 text-xl font-extrabold text-balance text-olive-ink max-[359px]:text-lg [overflow-wrap:anywhere]">{g.topic}</h2>
              <div className="divide-y divide-line">
                {g.items.map((item) => (
                  <LifestyleCard key={item.item_id} item={item} />
                ))}
              </div>
            </section>
          ))}
        </div>
      );
    }
    case "failed":
      return <GuideFailed prescriptionId={prescriptionId} onRetried={onRetried} />;
  }
}

function LifestyleCard({ item }: { item: LifestyleItem }) {
  return (
    <article className="py-4 first:pt-0 last:pb-0 [overflow-wrap:anywhere]">
      <div className="flex items-center gap-2">
        {item.is_contraindication && (
          <strong className="shrink-0 rounded-full bg-whitegold-light px-2 py-1 leading-6 text-sun-ink">금기 사항</strong>
        )}
        <h3 className="min-w-0 text-lg font-bold text-olive-ink">{item.drug_name}</h3>
      </div>
      <p className="mt-2 leading-7 break-keep">{item.text}</p>
      {item.my_situation && <p className="mt-2 rounded-xl bg-leaf-soft px-4 py-2 leading-7 break-keep text-olive-ink">{item.my_situation}</p>}
      {/* 검증에 걸린 금기 카드는 빠지지 않고 고정 문장으로 바뀌어 옵니다(명세 7-1 상태 표). 원문이 아니라 '확인이 필요해요' 그대로 */}
      {item.check === "fallback" && <CheckNotice />}
      <Fold summary={<span className="text-base font-bold">근거 보기</span>}>
        {item.source_text.map((line, i) => (
          <p key={i}>{line}</p>
        ))}
      </Fold>
    </article>
  );
}
