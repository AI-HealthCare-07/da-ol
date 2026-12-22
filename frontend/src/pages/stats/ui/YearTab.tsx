import FlowerSummary from "./FlowerSummary";
import { useEffect, useRef } from "react";
import type { DayState, YearStats } from "../api/stats";
import { NO_RECORD } from "./label";

// A-4 1년 탭 (REQ-MED-021, 명세 7-D year): 날짜별 꽃 잔디 그래프 + 월별 순응도 12개
const CELL_COLOR: Record<DayState, string> = {
  flower: "bg-leaf", // 꽃 핀 날
  soil: "bg-whitegold", // 다 못 먹은 지난날(빈 흙)
  empty: "bg-cream", // 예정 없음·오늘·미래
};
const CELL = 26; // 한 주 너비 21px + 간격 5px

export default function YearTab({ year, today }: { year: YearStats; today: string }) {
  const scrollRef = useRef<HTMLDivElement>(null);
  // 1월 1일 앞을 빈칸으로 채워 세로 7칸이 일~토가 되게 함 (getDay: 일 0 ~ 토 6). 홈 요일 미니 약통과 같은 주 기준 (12/14 디스코드)
  const offset = new Date(year.year, 0, 1).getDay();
  const flowers = year.days.filter((d) => d.state === "flower").length;

  // 처음엔 이번 주(오늘이 있는 세로줄)가 오른쪽 끝에 보이게 (와이어프레임 A-4). 잔디가 화면보다 넓어서 가로로 스크롤됨
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const index = Math.max(
      year.days.findIndex((d) => d.date === today),
      0,
    );
    const column = Math.floor((offset + index) / 7);
    el.scrollLeft = Math.max(0, (column + 1) * CELL - el.clientWidth);
  }, [year, today, offset]);

  return (
    <div className="space-y-4">
      <FlowerSummary title={`${year.year}년 피운 꽃`} value={`${flowers}송이`} />
      <section className="rounded-[26px] bg-white p-5 shadow-[0_5px_20px_#493b2108]">
        <h2 className="text-lg font-bold">날짜별 복약 기록</h2>
        <div ref={scrollRef} className="mt-4 overflow-x-auto pb-2">
          <div
            className="grid w-max grid-flow-col grid-rows-7 gap-[5px]"
            role="img"
            aria-label={`${year.year}년 날짜별 꽃 핀 날 ${flowers}일`}
          >
            {Array.from({ length: offset }, (_, i) => (
              <span key={`pad-${i}`} className="size-[21px]" />
            ))}
            {year.days.map((d) => (
              <span key={d.date} className={`size-[21px] rounded-[3px] ${CELL_COLOR[d.state]}`} />
            ))}
          </div>
        </div>
        <ul className="mt-2 flex flex-wrap gap-3 text-[14px] text-ink-sub">
          <li className="flex items-center gap-2">
            <span className={`size-3.5 rounded-[3px] ${CELL_COLOR.flower}`} />꽃 핀 날
          </li>
          <li className="flex items-center gap-2">
            <span className={`size-3.5 rounded-[3px] ${CELL_COLOR.soil}`} />빈 흙
          </li>
          <li className="flex items-center gap-2">
            <span className={`size-3.5 rounded-[3px] border border-line ${CELL_COLOR.empty}`} />기록 없음
          </li>
        </ul>
      </section>

      <section className="rounded-[26px] bg-white p-5 shadow-[0_5px_20px_#493b2108]">
        <h2 className="text-lg font-bold">월별 복약률</h2>
        <ul className="mt-4 grid grid-cols-4 gap-y-4">
          {year.months.map((m) => (
            <li key={m.month} className="text-center">
              <p className="text-[15px] text-ink-sub">{Number(m.month.slice(5))}월</p>
              <p className={m.adherence.percent === null ? "text-lg text-ink-sub" : "text-lg font-bold"}>
                {m.adherence.percent === null ? <><span aria-hidden="true">—</span><span className="sr-only">{NO_RECORD}</span></> : `${m.adherence.percent}%`}
              </p>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
