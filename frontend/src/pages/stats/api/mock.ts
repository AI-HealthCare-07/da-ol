import type { AdherenceWindow, DayState, StatDay, StatPeriod, StatsResponse, Weekday } from "./stats";

// VITE_USE_MOCK=true일 때 쓰는 복약 통계 가짜 데이터.
// 내 화단 목업(pages/garden/api/mock.ts)과 같은 기록: 하루 1회(저녁) 약, 오늘 12/11, 12/1~12/10 중 12/3·12/7만 못 먹음.
// → 일주일(12/4~12/10) 6/7, 한 달 8/10·꽃 8송이·최장 3일
const TODAY = "2026-12-11";
const PAST: DayState[] = ["flower", "flower", "soil", "flower", "flower", "flower", "soil", "flower", "flower", "flower"];
const WEEKDAYS: Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

function rate(taken: number, scheduled: number): AdherenceWindow {
  if (scheduled === 0) return { percent: null, taken_count: 0, scheduled_count: 0 };
  return { percent: Math.round((taken / scheduled) * 100), taken_count: taken, scheduled_count: scheduled };
}

const empty = rate(0, 0);

function iso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function week(): StatsResponse["week"] {
  const days: StatDay[] = Array.from({ length: 7 }, (_, i) => {
    const date = new Date(2026, 11, 4 + i);
    const taken = PAST[3 + i] === "flower" ? 1 : 0;
    return { date: iso(date), weekday: WEEKDAYS[(date.getDay() + 6) % 7], adherence: rate(taken, 1) };
  });
  return {
    start: "2026-12-04",
    end: "2026-12-10",
    adherence: rate(6, 7),
    days,
    time_slots: [
      { slot: "morning", adherence: empty },
      { slot: "lunch", adherence: empty },
      { slot: "dinner", adherence: rate(6, 7) },
      { slot: "bedtime", adherence: empty },
    ],
    most_missed_slot: null, // 한 번만 놓쳐서 표시 안 함
  };
}

function year(): StatsResponse["year"] {
  const days = [];
  for (let d = new Date(2026, 0, 1); d.getFullYear() === 2026; d.setDate(d.getDate() + 1)) {
    const inDecember = d.getMonth() === 11 ? PAST[d.getDate() - 1] : undefined;
    days.push({ date: iso(d), state: inDecember ?? ("empty" as DayState) });
  }
  const months = Array.from({ length: 12 }, (_, i) => ({
    month: `2026-${String(i + 1).padStart(2, "0")}`,
    adherence: i === 11 ? rate(8, 10) : empty,
  }));
  return { year: 2026, days, months };
}

export function mockGetStats(period: StatPeriod): Promise<StatsResponse> {
  return Promise.resolve({
    period,
    today: TODAY,
    week: period === "week" ? week() : null,
    month:
      period === "month"
        ? { month: "2026-12", adherence: rate(8, 10), flower_count: 8, longest_flower_run: 3 }
        : null,
    year: period === "year" ? year() : null,
  });
}
