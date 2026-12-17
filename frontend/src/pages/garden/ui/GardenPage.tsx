import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/shared/api/client";
import { useSwipe } from "@/shared/lib/useSwipe";
import HomeGardenNav from "@/shared/ui/HomeGardenNav";
import { getGarden, pillboxPath, type GardenResponse } from "../api/garden";
import AdherenceSummary from "./AdherenceSummary";
import DayPlant from "./DayPlant";
import GardenDayCell from "./GardenDayCell";
import GardenMonthNav from "./GardenMonthNav";

// A-3 내 화단 (REQ-MED-019, 명세 7-A GET /gardens/me): 달력 칸마다 그날 꽃·빈 흙, 위쪽에 연속 기록·순응도
// 홈 요일 줄에 없는 지난주 날짜 칸을 누르면 그날 약통(홈)으로 이동합니다(GardenDayCell).
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

export default function GardenPage() {
  const navigate = useNavigate();
  const swipe = useSwipe({ onSwipeLeft: () => navigate("/") });
  // 보는 달은 주소 /garden?month=YYYY-MM (없으면 이번 달). 약통에 갔다가 뒤로 와도 보던 달이 열림
  const [params, setParams] = useSearchParams();
  const month = params.get("month") ?? undefined;
  const [garden, setGarden] = useState<GardenResponse | null>(null);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0); // [다시 시도]를 누르면 바뀌어서 아래 effect가 다시 부름

  // 달을 빠르게 넘기면 늦게 온 이전 응답은 버림. 새 달이 올 때까지는 보던 달을 그대로 둠
  useEffect(() => {
    let alive = true;
    getGarden(month)
      .then((g) => {
        if (!alive) return;
        setGarden(g);
        setError(false);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        // 주소의 달이 볼 수 없는 달이거나 형식이 틀리면 이번 달로
        if (month && err instanceof ApiError && err.status === 422) setParams({}, { replace: true });
        else setError(true);
      });
    return () => {
      alive = false;
    };
  }, [month, retry, setParams]);

  const changeMonth = (next: string) =>
    setParams(next === garden?.today.slice(0, 7) ? {} : { month: next }, { replace: true });

  return (
    // 아래 여백은 끝까지 내렸을 때 떠 있는 상담 버튼이 그림 설명을 가리지 않을 만큼
    <div className="pb-20" {...swipe}>
      <HomeGardenNav current="garden" />
      <header className="mx-5 mb-3 flex items-center justify-between">
        <h1 className="text-[28px] font-bold">내 화단</h1>
        <Link to="/stats" className="tap flex items-center rounded-xl border-[1.5px] border-line bg-white px-4">
          통계
        </Link>
      </header>

      {error ? (
        <div className="px-5 py-10 text-center">
          <p className="text-ink-sub">화단을 불러오지 못했어요. 잠시 후 다시 시도해 주세요</p>
          <button
            type="button"
            onClick={() => setRetry((n) => n + 1)}
            className="tap mt-4 rounded-xl border-[1.5px] border-line bg-white px-5"
          >
            다시 시도
          </button>
        </div>
      ) : garden ? (
        <GardenContent garden={garden} onChangeMonth={changeMonth} />
      ) : (
        <p className="px-5 py-10 text-center text-ink-sub">불러오는 중…</p>
      )}
    </div>
  );
}

interface ContentProps {
  garden: GardenResponse;
  onChangeMonth: (month: string) => void;
}

function GardenContent({ garden, onChangeMonth }: ContentProps) {
  const [year, month] = garden.month.split("-").map(Number);
  const offset = new Date(Date.UTC(year, month - 1, 1)).getUTCDay(); // 1일 앞 빈칸 수 (일요일 시작)
  const position = (i: number) => ({ row: Math.floor((offset + i) / 7) + 1, column: ((offset + i) % 7) + 1 });

  // 누를 수 있는 날을 묶는 상자. 지난주 안에서 날짜가 이어지므로 상자도 하나. 수~토요일과 먼 지난달은 없음
  const canOpen = garden.days.map((d) => pillboxPath(d.date, garden.today) !== null);
  const boxLength = canOpen.filter(Boolean).length;
  const box = boxLength > 0 ? position(canOpen.indexOf(true)) : null;

  return (
    <>
      {!!garden.streak && (
        <p className="mx-5 mb-3 text-lg font-bold">
          연속 기록 <span className="text-leaf">{garden.streak}일째</span>
        </p>
      )}
      <AdherenceSummary adherence={garden.adherence} />
      <div className="mt-4">
        <GardenMonthNav garden={garden} onChange={onChangeMonth} />
      </div>
      {box && <p className="mx-5 mt-1 break-keep text-ink-sub">지난주 약은 상자 안의 날을 눌러 고칠 수 있어요</p>}
      <section aria-label={`${year}년 ${month}월 화단`} className="mx-3 mt-2 rounded-2xl bg-white px-1.5 py-3 shadow-sm">
        <div aria-hidden="true" className="grid grid-cols-7 text-center text-ink-sub">
          {WEEKDAYS.map((w) => (
            <span key={w}>{w}</span>
          ))}
        </div>
        <div className="mt-1 grid grid-cols-7 gap-y-1.5">
          {box && (
            <div
              aria-hidden="true"
              className="rounded-2xl border-2 border-whitegold bg-whitegold-light"
              style={{ gridRow: box.row, gridColumn: `${box.column} / span ${boxLength}` }}
            />
          )}
          {garden.days.map((day, i) => {
            const { row, column } = position(i);
            return (
              <div key={day.date} className="relative" style={{ gridRow: row, gridColumn: column }}>
                <GardenDayCell day={day} today={garden.today} />
              </div>
            );
          })}
        </div>
      </section>
      <ul className="mx-5 mt-3 flex items-end justify-between text-[14px] whitespace-nowrap text-ink-sub">
        <li className="flex items-end gap-1">
          <DayPlant state="flower" className="h-6 w-5" />다 먹은 날
        </li>
        <li className="flex items-end gap-1">
          <DayPlant state="soil" className="h-6 w-5" />다 못 먹은 날
        </li>
        <li>빈 칸: 약 없는 날</li>
      </ul>
    </>
  );
}
