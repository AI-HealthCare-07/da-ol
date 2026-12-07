import type { Done, LifestyleContent, LifestyleGuide as Guide, LifestyleItem } from "../api/guide";
import GuideFailed from "./GuideFailed";
import GuideProgress from "./GuideProgress";

// D-2 생활습관 가이드 탭 (REQ-GUIDE-002, 명세 7-1 lifestyle)
// 지금 먹는 약의 주의사항에서 건강 프로필에 맞는 줄을 고른 카드. 카드 하나 = 약 하나 × 주제 하나.
// 주제는 topics 순서(공통은 마지막), 주제 안의 카드 순서(금기 먼저 → 처방 약 순서)는 서버가 정해 줘요.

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
      if (items.length === 0) return <p>{EMPTY_TEXT[guide.status]}</p>;
      const groups = topics
        .map((topic) => ({ topic, items: items.filter((i) => i.topic === topic) }))
        .filter((g) => g.items.length > 0);
      return (
        <>
          {groups.map((g) => (
            <section key={g.topic}>
              <h2>{g.topic}</h2>
              {g.items.map((item) => (
                <LifestyleCard key={item.item_id} item={item} />
              ))}
            </section>
          ))}
        </>
      );
    }
    case "failed":
      return <GuideFailed prescriptionId={prescriptionId} onRetried={onRetried} />;
  }
}

function LifestyleCard({ item }: { item: LifestyleItem }) {
  return (
    <article>
      {item.is_contraindication && <strong>금기 사항</strong>}
      <h3>{item.drug_name}</h3>
      <p>{item.text}</p>
      {item.my_situation && <p>{item.my_situation}</p>}
      <details>
        <summary className="tap">근거 보기</summary>
        {item.source_text.map((line, i) => (
          <p key={i}>{line}</p>
        ))}
      </details>
    </article>
  );
}
