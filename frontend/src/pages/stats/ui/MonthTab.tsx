import FlowerSummary from "./FlowerSummary";
import type { MonthStats } from "../api/stats";
import { percentLabel } from "./label";

// A-4 한 달 탭 (REQ-MED-021, 명세 7-D month): 이번 달 순응도·피운 꽃·그달 안 최장 연속 숫자 카드 3개
export default function MonthTab({ month }: { month: MonthStats }) {
  const cards = [
    { title: "피운 꽃", value: `${month.flower_count}송이` },
    { title: "최장 연속 복약", value: `${month.longest_flower_run}일` }, // 전체 기간 최장 기록(MED-018)과 다른 숫자
  ];
  return (
    <>
      <FlowerSummary hasFlowers={month.flower_count > 0} flowerCode={month.representative_flower_code} title={`${Number(month.month.slice(5))}월 복약률`} value={percentLabel(month.adherence)} />
      <dl className="grid grid-cols-2 gap-2">
        {cards.map((c) => (
          <div key={c.title} className="row-span-2 grid grid-rows-subgrid rounded-[24px] bg-white p-4 shadow-card">
            <dt className="self-end break-keep text-base text-ink-sub">{c.title}</dt>
            <dd className=" text-[26px] font-extrabold tabular-nums text-olive-ink">{c.value}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}
