import { useId, useState } from "react";
import type { AdherenceWindow, WeekStats } from "../api/stats";
import { percentLabel, SLOT_LABEL, WEEKDAY_LABEL } from "./label";

// A-4 일주일 탭 (REQ-MED-021, 명세 7-D week): 어제까지 7일의 요일별 막대 + 시간대 4개 복용률
const BAR_HEIGHT = 82; // 막대 칸 높이(px). 100%일 때 이 높이

export default function WeekTab({ week, last30Days }: { week: WeekStats; last30Days?: AdherenceWindow }) {
  const gradient = useId();
  const [hintOpen, setHintOpen] = useState(false);
  const hintId = useId();
  const [pointerHint, setPointerHint] = useState(false);
  const peak = Math.max(...week.time_slots.map((s) => s.adherence.percent ?? 0));
  return (
    <>
      <section className="@container rounded-[24px] bg-olive-soft p-4 text-olive-ink">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <h2 className="text-lg font-bold">최근 7일 복약률</h2>
          {last30Days && (
            <p className="text-base">
              최근 30일 <strong className="ml-1 tabular-nums">{percentLabel(last30Days)}</strong>
            </p>
          )}
        </div>
        <p className={week.adherence.percent === null ? "mt-2 text-xl font-bold" : "mt-2 text-[42px] leading-tight font-extrabold tabular-nums tracking-tight"}>
          {percentLabel(week.adherence)}
        </p>
        <p className="mt-2 text-base text-ink-sub">
          {Number(week.start.slice(5, 7))}월 {Number(week.start.slice(8))}일 ~ {Number(week.end.slice(5, 7))}월{" "}
          {Number(week.end.slice(8))}일
        </p>

        {/* 요일별 막대: 높이 = 그날 복용률. 예정이 없던 날은 빈 막대 */}
        <p className="mt-3 text-right text-sm @min-[21rem]:hidden">단위 %</p>
        <ul className="mt-1 grid grid-cols-7 @min-[21rem]:mt-6">
          {week.days.map((d) => (
            <li key={d.date} className="flex flex-col items-center gap-2">
              <span aria-hidden="true" className="text-sm font-semibold tabular-nums tracking-tight">
                {d.adherence.percent === null ? "-" : <>{d.adherence.percent}<span className="hidden @min-[21rem]:inline">%</span></>}
              </span>
              <div
                className="flex w-[18px] items-end overflow-hidden rounded-full bg-leaf-soft"
                style={{ height: BAR_HEIGHT }}
                role="img"
                aria-label={`${WEEKDAY_LABEL[d.weekday]}요일 ${percentLabel(d.adherence)}`}
              >
                {d.adherence.percent !== null && (
                  <div className="w-full rounded-full bg-olive" style={{ height: `${d.adherence.percent}%` }} />
                )}
              </div>
              <span className="text-base">{WEEKDAY_LABEL[d.weekday]}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-[24px] bg-white p-4 shadow-card">
        <h2 className="text-lg font-bold text-olive-ink">시간대별 복약률</h2>
        <div className="relative mt-4 pt-24">
          <svg aria-hidden="true" className="absolute top-24 h-24 w-full overflow-visible text-olive" viewBox="0 0 400 100" preserveAspectRatio="none">
            <defs>
              <linearGradient id={gradient} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="100">
                <stop stopColor="#b5bf65" stopOpacity=".35" />
                <stop offset="1" stopColor="#b5bf65" stopOpacity=".04" />
              </linearGradient>
              {["left", "right", "both"].map((edge) => (
                <linearGradient id={`${gradient}-${edge}`} key={edge}>
                  <stop stopColor="white" stopOpacity={edge === "right" ? 1 : 0} />
                  <stop offset=".28" stopColor="white" />
                  <stop offset=".72" stopColor="white" />
                  <stop offset="1" stopColor="white" stopOpacity={edge === "left" ? 1 : 0} />
                </linearGradient>
              ))}
            </defs>
            {week.time_slots.map((slot, i) => {
              const start = slot.adherence.percent;
              const next = week.time_slots[i + 1];
              if (!next) return null;
              const end = next.adherence.percent;
              const missing = start === null || end === null;
              const fadeLeft = week.time_slots[i - 1]?.adherence.percent == null;
              const fadeRight = week.time_slots[i + 2]?.adherence.percent == null;
              const edge = fadeLeft && fadeRight ? "both" : fadeLeft ? "left" : fadeRight ? "right" : null;
              const maskId = `${gradient}-fade-${i}`;
              const y1 = 100 - (start ?? 0);
              const y2 = 100 - (end ?? 0);
              const x = i * 100 + 50;
              const curve = `M${x} ${y1} C${x + 40} ${y1} ${x + 60} ${y2} ${x + 100} ${y2}`;
              return (
                <g key={slot.slot}>
                  {!missing && edge && (
                    <mask id={maskId}>
                      <rect x={x} width="100" height="100" fill={`url(#${gradient}-${edge})`} />
                    </mask>
                  )}
                  {!missing && <path d={`${curve} V100 H${x} Z`} fill={`url(#${gradient})`} mask={edge ? `url(#${maskId})` : undefined} />}
                  <path d={curve} fill="none" stroke={missing ? "#969690" : "currentColor"} strokeWidth={3} strokeDasharray={missing ? "5 4" : undefined} vectorEffect="non-scaling-stroke" />
                </g>
              );
            })}
          </svg>
          <ul className="grid grid-cols-4 text-center">
            {week.time_slots.map(({ slot, adherence: { percent } }) => (
              <li key={slot} className="relative pt-28">
                {SLOT_LABEL[slot]}
                <span className="absolute inset-x-0 top-0 h-24">
                  <span className="absolute inset-x-0 flex -translate-y-1/2 flex-col items-center" style={{ top: `${100 - (percent ?? 0)}%` }}>
                    {slot === week.most_missed_slot && percent !== null && (
                      <>
                        <button
                          type="button"
                          aria-label={`${SLOT_LABEL[slot]} · 놓치기 쉬운 시간대예요`}
                          aria-expanded={hintOpen}
                          aria-controls={hintId}
                          onClick={(event) => {
                            setPointerHint(event.detail > 0);
                            setHintOpen((open) => !open);
                          }}
                          onBlur={() => setHintOpen(false)}
                          onKeyDown={(event) => {
                            if (event.key === "Escape") setHintOpen(false);
                          }}
                          className="group absolute bottom-7 grid size-12 cursor-pointer place-items-center rounded-full"
                        >
                          <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" className="text-sun-ink motion-safe:transition-transform motion-safe:duration-[120ms] motion-safe:ease-out motion-safe:group-[:active:not(:focus-visible)]:scale-[.97]">
                            <circle cx="12" cy="12" r="12" className="fill-whitegold" />
                            <path d="M12 6.5v6.25" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
                            <circle cx="12" cy="17.25" r="1.5" fill="currentColor" />
                          </svg>
                        </button>
                        <span
                          id={hintId}
                          aria-hidden={!hintOpen}
                          className={`pointer-events-none absolute z-10 flex w-full justify-center ${hintOpen ? "opacity-100" : "opacity-0"} ${pointerHint ? "transition-opacity duration-150 ease-out" : ""}`}
                          style={{ bottom: `max(4.5rem, ${2.875 + (peak - percent) * 0.06}rem)` }}
                        >
                          <span className={`w-48 shrink-0 rounded-xl bg-whitegold-light px-1 py-2 text-center text-sm font-bold text-sun-ink shadow-sm ${
                            slot === "morning" ? "translate-x-[35%]" : slot === "bedtime" ? "-translate-x-[35%]" : ""
                          }`}>
                            {SLOT_LABEL[slot]} · 놓치기 쉬운 시간대예요
                          </span>
                          <span className="absolute -bottom-1 size-2 rotate-45 bg-whitegold-light" />
                        </span>
                      </>
                    )}
                    <span className={`absolute bottom-3 whitespace-nowrap rounded-md bg-white/90 px-1 font-bold tabular-nums ${percent === null ? "text-[#71716b]" : "text-olive-ink"}`}>
                      {percent === null ? <><span aria-hidden="true">0%</span><span className="sr-only">복약 예정 없음</span></> : `${percent}%`}
                    </span>
                    <span className={`size-3 rounded-full border-[3px] bg-white ${percent === null ? "border-[#969690]" : "border-olive"}`} />
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        {week.time_slots.some((s) => s.adherence.percent === null) && (
          <p className="mt-4 text-right text-sm text-[#71716b]">회색 0% · 복약 예정 없음</p>
        )}
      </section>
    </>
  );
}
