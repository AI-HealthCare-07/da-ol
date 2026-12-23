import type { Adherence, AdherenceWindow } from "../api/garden";

// 화단 위쪽 순응도 (REQ-MED-006). 숫자와 "기록이 없어요"만 보여 줍니다(복용을 다그치는 문구 없음).
// 데이터는 화단 화면이 getGarden()으로 불러 넘겨 줍니다.
function label(rate: AdherenceWindow): string {
  return rate.percent === null ? "기록이 없어요" : `${rate.percent}%`;
}

export default function AdherenceSummary({ adherence }: { adherence: Adherence }) {
  const items = [
    { title: "최근 7일", rate: adherence.last_7_days },
    { title: "최근 30일", rate: adherence.last_30_days },
  ];
  return (
    <div className="mx-4 mt-3 text-center lg:hidden">
      <h2 className="flex items-center gap-3 text-base font-semibold text-olive-ink before:h-px before:flex-1 before:bg-olive-line after:h-px after:flex-1 after:bg-olive-line">
        어제까지 복약률
      </h2>
      <dl aria-label="어제까지 복약률" className="mt-1 grid grid-cols-2 divide-x divide-olive-line">
        {items.map(({ title, rate }) => (
          <div key={title} className="flex flex-wrap items-baseline justify-center gap-x-2 break-keep">
            <dt className="text-base text-ink">{title}</dt>
            <dd className={rate.percent === null ? "text-base text-ink-sub" : "text-xl font-extrabold tabular-nums text-olive-ink"}>
              {label(rate)}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
