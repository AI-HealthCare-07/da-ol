import type { MonthStats } from "../api/stats";
import { percentLabel } from "./label";

// A-4 한 달 탭 (REQ-MED-021, 명세 7-D month): 이번 달 순응도·피운 꽃·그달 안 최장 연속 숫자 카드 3개
export default function MonthTab({ month }: { month: MonthStats }) {
  const cards = [
    { title: "이번 달 복약", value: percentLabel(month.adherence) },
    { title: "피운 꽃", value: `${month.flower_count}송이` },
    { title: "이번 달 최장 연속", value: `${month.longest_flower_run}일` }, // 전체 기간 최장 기록(MED-018)과 다른 숫자
  ];
  return (
    <div className="space-y-3">
      <p className="text-ink-sub">{Number(month.month.slice(5))}월</p>
      <dl className="grid grid-cols-1 gap-3">
        {cards.map((c) => (
          <div key={c.title} className="rounded-2xl bg-white px-4 py-4 shadow-sm">
            <dt className="text-base text-ink-sub">{c.title}</dt>
            <dd className="mt-1 text-2xl font-bold text-ink">{c.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
