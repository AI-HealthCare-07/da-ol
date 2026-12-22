import type { WeekStats } from "../api/stats";
import { NO_RECORD, percentLabel, SLOT_LABEL, WEEKDAY_LABEL } from "./label";

// A-4 일주일 탭 (REQ-MED-021, 명세 7-D week): 어제까지 7일의 요일별 막대 + 시간대 4개 복용률
const BAR_HEIGHT = 82; // 막대 칸 높이(px). 100%일 때 이 높이

export default function WeekTab({ week }: { week: WeekStats }) {
  return (
    <div className="space-y-4">
      <section className="rounded-[26px] bg-olive-soft p-5 text-olive-ink">
        <h2 className="font-bold">최근 7일 복약률</h2>
        <p className={week.adherence.percent === null ? "mt-2 text-xl font-bold" : "mt-1 text-[42px] leading-tight font-extrabold tracking-tight"}>
          {percentLabel(week.adherence)}
        </p>
        <p className="mt-2 text-[15px] text-ink-sub">
          {Number(week.start.slice(5, 7))}월 {Number(week.start.slice(8))}일 ~ {Number(week.end.slice(5, 7))}월{" "}
          {Number(week.end.slice(8))}일
        </p>

        {/* 요일별 막대: 높이 = 그날 복용률. 예정이 없던 날은 빈 막대 */}
        <ul className="mt-6 grid grid-cols-7">
          {week.days.map((d) => (
            <li key={d.date} className="flex flex-col items-center gap-2">
              <span className="text-sm max-[360px]:text-xs">
                {d.adherence.percent === null ? "-" : `${d.adherence.percent}%`}
              </span>
              <div
                className="flex w-[18px] items-end overflow-hidden rounded-full bg-white/60"
                style={{ height: BAR_HEIGHT }}
                role="img"
                aria-label={`${WEEKDAY_LABEL[d.weekday]}요일 ${percentLabel(d.adherence)}`}
              >
                {d.adherence.percent !== null && (
                  <div className="w-full rounded-full bg-olive/90" style={{ height: `${d.adherence.percent}%` }} />
                )}
              </div>
              <span className="text-base">{WEEKDAY_LABEL[d.weekday]}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="rounded-[26px] bg-white p-5 shadow-[0_5px_20px_#493b2108]">
        <h2 className="text-lg font-bold">시간대별 복약률</h2>
        <ul className="mt-4 space-y-3">
          {week.time_slots.map((s) => (
            <li key={s.slot} className="flex items-center gap-2">
              <span className="w-16 flex-none">{SLOT_LABEL[s.slot]}</span>
              <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-leaf-soft" hidden={s.adherence.percent === null}>
                {s.adherence.percent !== null && (
                  <div className="h-full rounded-full bg-olive/90" style={{ width: `${s.adherence.percent}%` }} />
                )}
              </div>
              <span
                className={`ml-auto flex-none text-right ${s.adherence.percent === null ? "text-[15px] text-ink-sub" : "font-bold"}`}
              >
                {s.adherence.percent === null ? NO_RECORD : `${s.adherence.percent}%`}
              </span>
            </li>
          ))}
        </ul>
        {/* 사실만 알려 줌. 2회 이상 놓친 시간대가 없으면 표시하지 않음(명세 7-D most_missed_slot) */}
        {week.most_missed_slot && (
          <p className="mt-6 rounded-xl bg-whitegold-light px-4 py-2">
            놓치기 쉬운 시간대: <span className="font-bold">{SLOT_LABEL[week.most_missed_slot]}</span>
          </p>
        )}
      </section>
    </div>
  );
}
