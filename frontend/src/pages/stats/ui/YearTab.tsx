import FlowerSummary from "./FlowerSummary";
import { useLayoutEffect, useRef } from "react";
import type { DayState, YearStats } from "../api/stats";
import { NO_RECORD } from "./label";

// A-4 1년 탭 (REQ-MED-021, 명세 7-D year): 날짜별 꽃 잔디 그래프 + 월별 순응도 12개
const CELL_COLOR: Record<DayState, string> = {
  flower: "bg-[#849956]", // 다 먹은 날
  soil: "bg-whitegold", // 다 못 먹은 지난날(다 못 먹은 날)
  empty: "bg-cream", // 예정 없음·오늘·미래
};
const CELL = 26; // 한 주 너비 21px + 간격 5px

export default function YearTab({ year, today }: { year: YearStats; today: string }) {
  const scrollRef = useRef<HTMLDivElement>(null);
  // 1월 1일 앞을 빈칸으로 채워 세로 7칸이 일~토가 되게 함 (getDay: 일 0 ~ 토 6). 홈 요일 미니 약통과 같은 주 기준 (12/14 디스코드)
  const offset = new Date(year.year, 0, 1).getDay();
  const flowers = year.days.filter((d) => d.state === "flower").length;

  // 처음엔 이번 주(오늘이 있는 세로줄)가 오른쪽 끝에 보이게 (와이어프레임 A-4). 잔디가 화면보다 넓어서 가로로 스크롤됨
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const index = Math.max(
      year.days.findIndex((d) => d.date === today),
      0,
    );
    const column = Math.floor((offset + index) / 7);
    const updateEdges = () => {
      const left = el.scrollLeft > 1 ? "transparent, black 12px" : "black";
      const right = el.scrollWidth - el.clientWidth - el.scrollLeft > 1 ? "black calc(100% - 12px), transparent" : "black";
      el.style.maskImage = `linear-gradient(to right, ${left}, ${right})`;
    };
    el.scrollLeft = Math.max(0, (column + 1) * CELL + 8 - el.clientWidth);
    updateEdges();

    // 회전으로 스크롤 범위가 잠시 좁아져도 사용자가 보던 왼쪽 주를 기억합니다.
    let anchor = el.scrollLeft;
    let previousLimit = el.scrollWidth - el.clientWidth;
    const trackScroll = () => {
      const limit = Math.max(0, el.scrollWidth - el.clientWidth);
      if (el.scrollLeft !== Math.min(anchor, limit, previousLimit)) {
        anchor = el.scrollLeft;
      }
      updateEdges();
    };
    const observer = new ResizeObserver(() => {
      trackScroll();
      previousLimit = el.scrollWidth - el.clientWidth;
      el.scrollLeft = anchor;
      updateEdges();
    });
    observer.observe(el);
    el.addEventListener("scroll", trackScroll);
    return () => {
      observer.disconnect();
      el.removeEventListener("scroll", trackScroll);
    };
  }, [year, today, offset]);

  return (
    <>
      <FlowerSummary hasFlowers={flowers > 0} flowerCode={year.representative_flower_code} title={`${year.year}년 피운 꽃`} value={`${flowers}송이`} />
      <div className="min-w-0 space-y-2">
        <section className="rounded-[24px] bg-white p-4 shadow-card">
          <h2 className="text-lg font-bold text-olive-ink">날짜별 복약 기록</h2>
          <p className="mt-2 text-base text-ink-sub">좌우로 스크롤해 다른 달을 볼 수 있어요.</p>
          <div ref={scrollRef} tabIndex={0} role="region" aria-label="월별 날짜 기록" className="mt-4 overflow-x-auto pb-2">
            <div className="relative mb-2 h-6 text-base font-bold text-ink-sub">
              {year.days.map((day, index) => day.date.endsWith("-01") && (
                <span key={day.date} className="absolute whitespace-nowrap" style={{ left: Math.floor((offset + index) / 7) * CELL }}>
                  {Number(day.date.slice(5, 7))}월
                </span>
              ))}
            </div>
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
          <ul className="mt-2 flex flex-wrap gap-2 text-base text-ink-sub">
            <li className="flex items-center gap-2">
              <span className={`size-3.5 rounded-[3px] ${CELL_COLOR.flower}`} />다 먹은 날
            </li>
            <li className="flex items-center gap-2">
              <span className={`size-3.5 rounded-[3px] ${CELL_COLOR.soil}`} />다 못 먹은 날
            </li>
            <li className="flex items-center gap-2">
              <span className={`size-3.5 rounded-[3px] border border-line ${CELL_COLOR.empty}`} />기록 없음
            </li>
          </ul>
        </section>

        <section className="rounded-[24px] bg-white p-4 shadow-card">
          <h2 className="text-lg font-bold text-olive-ink">월별 복약률</h2>
          <ul className="mt-4 grid grid-cols-4 gap-2">
            {year.months.map((m) => (
              <li key={m.month} className={`rounded-xl py-2 text-center tabular-nums ${m.adherence.percent === null ? "bg-cream" : "bg-leaf-soft"}`}>
                <p className="text-base text-ink-sub">{Number(m.month.slice(5))}월</p>
                <p className={m.adherence.percent === null ? "text-lg text-ink-sub" : "text-lg font-bold text-olive-ink"}>
                  {m.adherence.percent === null ? <><span aria-hidden="true">—</span><span className="sr-only">{NO_RECORD}</span></> : `${m.adherence.percent}%`}
                </p>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </>
  );
}
