import { useEffect, useState } from "react";
import { getStats, type StatPeriod, type StatsResponse } from "../api/stats";
import MonthTab from "./MonthTab";
import WeekTab from "./WeekTab";
import YearTab from "./YearTab";

// A-4 복약 통계 (REQ-MED-021, 명세 7-D GET /stats/me). '내 화단'(A-3)의 `통계` 버튼으로 들어옴
const TABS = [
  { value: "week", label: "일주일" },
  { value: "month", label: "한 달" },
  { value: "year", label: "1년" },
] as const;

export default function StatsPage() {
  const [period, setPeriod] = useState<StatPeriod>("week");
  const [data, setData] = useState<StatsResponse | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0); // [다시 시도]를 누르면 바뀌어서 아래 effect가 다시 부름

  // 탭을 누를 때마다 그 기간만 불러옴. 탭을 빠르게 바꾸면 늦게 온 이전 응답은 버림
  useEffect(() => {
    let alive = true;
    getStats(period)
      .then((res) => alive && setData(res))
      .catch(() => alive && setError("복약 통계를 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
    return () => {
      alive = false;
    };
  }, [period, retry]);

  const changeTab = (next: StatPeriod) => {
    if (next === period) return;
    setData(null);
    setError("");
    setPeriod(next);
  };

  const again = () => {
    setError("");
    setRetry((n) => n + 1);
  };

  return (
    <div className="px-5 pt-2 pb-8">
      <div className="mb-4 grid grid-cols-3 gap-2">
        {TABS.map((t) => (
          <button
            key={t.value}
            type="button"
            onClick={() => changeTab(t.value)}
            aria-pressed={period === t.value}
            className={`tap rounded-xl border-[1.5px] ${
              period === t.value ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="py-10 text-center">
          <p className="text-ink-sub">{error}</p>
          <button type="button" onClick={again} className="tap mt-4 rounded-xl border-[1.5px] border-line bg-white px-5">
            다시 시도
          </button>
        </div>
      )}
      {!error && !data && <p className="py-10 text-center text-ink-sub">불러오는 중...</p>}
      {data?.week && <WeekTab week={data.week} />}
      {data?.month && <MonthTab month={data.month} />}
      {data?.year && <YearTab year={data.year} today={data.today} />}
    </div>
  );
}
