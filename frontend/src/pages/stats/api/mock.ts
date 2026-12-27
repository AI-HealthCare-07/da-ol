import { TODAY, THIS_MONTH, TAKEN, stateOf, flowerCodeOf } from "@/shared/api/mockFlowerHistory";
import type { AdherenceWindow, DayState, StatPeriod, StatsResponse, Weekday } from "./stats";

const WEEKDAYS: Weekday[] = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const year = Number(TODAY.slice(0, 4));
type Day = { date: string; state: DayState; weekday: Weekday };
const days: Day[] = [];
for (let d = new Date(Date.UTC(year, 0, 1)); d.getUTCFullYear() === year; d.setUTCDate(d.getUTCDate() + 1)) {
  const date = d.toISOString().slice(0, 10);
  days.push({ date, state: stateOf(date), weekday: WEEKDAYS[d.getUTCDay()] });
}

function rate(records: Day[], doses = 8, missed = 8 - TAKEN.soil): AdherenceWindow {
  const scheduled = records.filter((d) => d.state !== "empty").length * doses;
  const taken = scheduled - records.filter((d) => d.state === "soil").length * missed;
  return { percent: scheduled ? Math.round((taken / scheduled) * 100) : null, taken_count: taken, scheduled_count: scheduled };
}

// 모의 화단에는 튤립과 기본 꽃만 있고, 동률이면 유료인 튤립이 대표 꽃입니다.
function summary(records: Day[]) {
  const flowers = records.filter((d) => d.state === "flower");
  const tulips = flowers.filter((d) => flowerCodeOf(d.date) === "tulip").length;
  let run = 0;
  let longest = 0;
  for (const day of records) {
    if (day.state === "soil") run = 0;
    if (day.state === "flower") longest = Math.max(longest, ++run);
  }
  return {
    representative_flower_code: tulips && tulips * 2 >= flowers.length ? "tulip" : "daisy",
    longest_flower_run: longest,
    flower_count: flowers.length,
  };
}

export function mockGetStats(period: StatPeriod): Promise<StatsResponse> {
  const recent = days.filter((d) => d.date < TODAY).slice(-7);
  const month = days.filter((d) => d.date.startsWith(THIS_MONTH));
  return Promise.resolve({
    period,
    today: TODAY,
    week: period === "week" ? {
      start: recent[0].date,
      end: recent[6].date,
      adherence: rate(recent),
      days: recent.map((day) => ({
        date: day.date, weekday: day.weekday, adherence: rate([day]),
      })),
      time_slots: [
        { slot: "morning", adherence: rate(recent, 3, 0) },
        { slot: "lunch", adherence: rate(recent, 3, 0) },
        { slot: "dinner", adherence: rate(recent, 2, 2) },
        { slot: "bedtime", adherence: rate([]) },
      ],
      most_missed_slot: "dinner",
    } : null,
    month: period === "month" ? { month: THIS_MONTH, adherence: rate(month), ...summary(month) } : null,
    year: period === "year" ? {
      year, days,
      representative_flower_code: summary(days).representative_flower_code,
      months: Array.from({ length: 12 }, (_, i) => {
        const month = `${year}-${String(i + 1).padStart(2, "0")}`;
        return { month, adherence: rate(days.filter((d) => d.date.startsWith(month))) };
      }),
    } : null,
  });
}
