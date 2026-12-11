import type { Adherence, AdherenceWindow } from "../api/garden";

// 화단 위쪽 순응도 (REQ-MED-006). 숫자와 "기록이 없어요"만 보여 줍니다(복용을 다그치는 문구 없음).
// 데이터는 화단 화면이 getGarden()으로 불러 넘겨 줍니다.
function label(window: AdherenceWindow): string {
  return window.percent === null ? "기록이 없어요" : `${window.percent}%`;
}

export default function AdherenceSummary({ adherence }: { adherence: Adherence }) {
  const items = [
    { title: "최근 7일", window: adherence.last_7_days },
    { title: "최근 30일", window: adherence.last_30_days },
  ];
  return (
    <dl className="mx-5 flex gap-3">
      {items.map(({ title, window }) => (
        <div key={title} className="flex-1 rounded-2xl bg-white px-4 py-3">
          <dt className="text-base text-ink-sub">{title} 복약</dt>
          <dd className="mt-1 text-xl font-bold text-ink">{label(window)}</dd>
        </div>
      ))}
    </dl>
  );
}
