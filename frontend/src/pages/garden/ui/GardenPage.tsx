import { useEffect, useLayoutEffect, useRef, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useNavigate, useSearchParams } from "react-router";
import { getHome } from "@/shared/api/home";
import { ApiError } from "@/shared/api/client";
import { setHeaderPoints } from "@/shared/lib/headerPoints";
import { useSwipe } from "@/shared/lib/useSwipe";
import { getGarden, hasEditableInPrevMonth, pillboxPath, type GardenResponse } from "../api/garden";
import DayPlant from "./DayPlant";
import GardenFence from "./GardenFence";
import GardenDayCell, { type TodayStatus } from "./GardenDayCell";
import GardenMonthNav from "./GardenMonthNav";
import StreakFairy from "./StreakFairy";
import NextFlowerRow from "./NextFlowerRow";

// A-3 내 화단 (REQ-MED-019, 명세 7-A GET /gardens/me): 달력 칸마다 그날 꽃·빈 흙, 위쪽에 연속 기록·다음 꽃
// 홈 요일 줄에 없는 지난주 날짜 칸을 누르면 그날 약통(홈)으로 이동합니다(GardenDayCell).
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

interface GardenPageProps {
  garden: GardenResponse | null;
  setGarden: (garden: GardenResponse) => void;
}

export default function GardenPage({ garden, setGarden }: GardenPageProps) {
  const navigate = useNavigate();
  const swipe = useSwipe({ onSwipeLeft: () => navigate("/"), cancelOnVerticalMove: true });
  // 보는 달은 주소 /garden?month=YYYY-MM (없으면 이번 달). 약통에 갔다가 뒤로 와도 보던 달이 열림
  const [params, setParams] = useSearchParams();
  const month = params.get("month") ?? undefined;
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0); // [다시 시도]를 누르면 바뀌어서 아래 effect가 다시 부름
  const lastLoadAt = useRef(0); // 마지막으로 화단을 부른 시각. 불러온 직후에 아래 확인을 또 하지 않게
  // 화단 요청 번호. 자동 갱신과 [다시 시도]가 겹치면, 이미 보여 준 응답보다 먼저 보낸 요청의 늦은 응답은 버림
  // (마지막 요청만 받으면, 조용히 실패한 자동 갱신 때문에 기다리던 응답까지 버려질 수 있어 '보여 준 번호'와 비교)
  const requestSeq = useRef(0);
  const shownSeq = useRef(0);

  // 헤더 오른쪽 `포인트 N P` (명세 7-H, REQ-MED-022)
  const pointBalance = garden?.point_balance;
  useEffect(() => {
    if (pointBalance !== undefined) setHeaderPoints(pointBalance);
  }, [pointBalance]);

  // 달을 빠르게 넘기면 늦게 온 이전 응답은 버림. 새 달이 올 때까지는 보던 달을 그대로 둠
  useEffect(() => {
    let alive = true;
    const seq = ++requestSeq.current;
    lastLoadAt.current = Date.now();
    getGarden(month)
      .then((g) => {
        if (!alive || seq < shownSeq.current) return;
        shownSeq.current = seq;
        setGarden(g);
        setError(null);
      })
      .catch((err: unknown) => {
        if (!alive || seq < shownSeq.current) return;
        // 주소의 달이 볼 수 없는 달이거나 형식이 틀리면 이번 달로
        if (month && err instanceof ApiError && err.status === 422) setParams({}, { replace: true });
        else setError(err instanceof ApiError ? err.message : "화단을 불러오지 못했어요. 잠시 후 다시 시도해 주세요");
      });
    return () => {
      alive = false;
    };
  }, [month, retry, setParams, setGarden]);

  // 화면을 켜 둔 채 서버의 '오늘'이 바뀌면 누를 수 있는 지난주 날짜도 바뀌므로 다시 불러오기 (홈과 같은 방식)
  // 화면으로 돌아올 때 + 켜 둔 동안 5분마다, 요청은 1분에 한 번까지. 실패하면 보던 화단을 그대로 두고 다음 확인 때 다시
  useEffect(() => {
    let alive = true;
    const refresh = () => {
      if (document.visibilityState !== "visible" || Date.now() - lastLoadAt.current < 60_000) return;
      const seq = ++requestSeq.current;
      lastLoadAt.current = Date.now();
      getGarden(month)
        .then((g) => {
          if (!alive || seq < shownSeq.current) return;
          shownSeq.current = seq;
          setGarden(g);
          setError(null);
        })
        .catch(() => {});
    };
    const interval = window.setInterval(refresh, 5 * 60_000);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      alive = false;
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [month, setGarden]);

  const changing = !!garden && garden.month !== (month ?? garden.today.slice(0, 7));
  const changeMonth = (next: string) =>
    setParams(next === garden?.today.slice(0, 7) ? {} : { month: next }, { replace: true });

  return (
    <div className="pb-6 lg:pb-2">
      <div className="bg-olive-soft pb-2 lg:pb-4 lg:rounded-[24px] lg:pt-4" {...swipe}>
        <header className="mx-4 mb-2 flex items-center justify-between lg:sr-only">
          <h1 className="text-[28px] font-black leading-tight">내 화단</h1>
          <Link
            to="/stats"
            className="tap inline-flex items-center gap-1 rounded-full bg-white px-2 text-base font-bold whitespace-nowrap text-olive-ink shadow-card hover:bg-leaf-soft active:shadow-none min-[390px]:px-3 lg:hidden"
          >
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor">
              <rect x="2" y="10" width="4" height="8" rx="2" />
              <rect x="8" y="2" width="4" height="16" rx="2" />
              <rect x="14" y="6" width="4" height="12" rx="2" />
            </svg>
            복약 통계
          </Link>
        </header>
        {garden ? (
          <div className="mx-4 grid grid-cols-2 divide-x divide-olive-line rounded-2xl bg-white shadow-card py-2 text-center">
            {garden.streak != null && garden.streak > 0 && (
              <section className="flex flex-col items-center justify-center gap-2 px-2 text-olive-ink only:col-span-2">
                <h2 className="text-base font-bold">연속 기록</h2>
                <div className="flex w-full items-center justify-center gap-2">
                  <StreakFairy />
                  <p className="inline-flex items-baseline gap-1 whitespace-nowrap tabular-nums text-[28px] font-extrabold leading-none tracking-tight max-[360px]:text-2xl">
                    <span className="leading-none">{garden.streak}</span><span className="text-lg font-bold leading-none">일째</span>
                  </p>
                </div>
              </section>
            )}
            <NextFlowerRow />
          </div>
        ) : !error && (
          <div aria-hidden="true" className="mx-4 h-28 rounded-2xl bg-white shadow-card" />
        )}
      </div>

      <div className="bg-olive-soft lg:bg-transparent">
        <div className="rounded-t-[24px] bg-cream pt-2 lg:rounded-none lg:pt-3">
          {error ? (
            <LoadStatus error={error} onRetry={() => {
              setError(null);
              setRetry((n) => n + 1);
            }} />
          ) : garden ? (
            <GardenContent garden={garden} changing={changing} onChangeMonth={changeMonth} />
          ) : (
            <LoadStatus />
          )}
        </div>
      </div>
    </div>
  );
}

interface ContentProps {
  garden: GardenResponse;
  changing: boolean;
  onChangeMonth: (month: string) => void;
}

function GardenContent({ garden, changing, onChangeMonth }: ContentProps) {
  const [year, month] = garden.month.split("-").map(Number);
  const offset = new Date(Date.UTC(year, month - 1, 1)).getUTCDay(); // 1일 앞 빈칸 수 (일요일 시작)
  const paths = garden.days.map((day) => pillboxPath(day.date, garden.today));
  const dayGrid = useRef<HTMLDivElement>(null);
  const previousMonth = useRef(garden.month);

  // 첫 진입이나 같은 달의 기록 갱신에는 날짜 칸을 흐리게 하지 않는다.
  useLayoutEffect(() => {
    if (previousMonth.current === garden.month) return;
    previousMonth.current = garden.month;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const fade = dayGrid.current?.animate(
      [{ opacity: 0.35 }, { opacity: 1 }],
      { duration: 150, easing: "ease-out" },
    );
    return () => fade?.cancel();
  }, [garden.month]);

  // 화단의 empty만으로는 오늘 복약이 진행 중인지 예정이 없는지 알 수 없다.
  const today = garden.days.find((day) => day.date === garden.today && day.state === "empty");
  const [result, setResult] = useState<{ day: typeof today; status: TodayStatus }>();
  useEffect(() => {
    if (!today) return;
    let active = true;
    getHome().then((home) => {
      if (!active) return;
      if (!home.is_today || home.date !== today.date) {
        setResult({ day: today, status: "홈에서 확인" });
        return;
      }
      const { done_count, total_count } = home.day_summary;
      const status = done_count < total_count ? "진행 중"
        : total_count === 0 && !home.schedule_check_items.length ? "복약 예정 없음"
        : "홈에서 확인";
      setResult({ day: today, status });
    }).catch(() => {
      if (active) setResult({ day: today, status: "홈에서 확인" });
    });
    return () => { active = false; };
  }, [today]);

  const todayStatus = today && result?.day === today ? result.status : undefined;
  const empty = garden.days.every((day) => day.state === "empty") && (!today || todayStatus === "복약 예정 없음");

  return (
    <>
      <GardenMonthNav garden={garden} onChange={onChangeMonth} changing={changing} />
      <section aria-label={`${year}년 ${month}월 화단`} className="mx-4 mt-2 rounded-[24px] bg-white p-2 shadow-card short-screen:mt-0 lg:mx-0 lg:px-4">
        <div aria-hidden="true" className="grid grid-cols-7 text-center font-bold text-olive-ink">
          {WEEKDAYS.map((w) => (
            <span key={w}>{w}</span>
          ))}
        </div>
        <div ref={dayGrid} inert={changing} className="mt-2 grid grid-cols-7 gap-y-2">
          {Array.from({ length: offset }, (_, i) => <span key={i} aria-hidden="true" />)}
          {garden.days.map((day, i) => (
            <GardenDayCell
              key={day.date}
              emptyMonth={empty}
              todayStatus={todayStatus}
              day={day}
              today={garden.today}
              path={paths[i]}
              joinLeft={Boolean(paths[i - 1]) && (offset + i) % 7 !== 0}
              joinRight={Boolean(paths[i + 1]) && (offset + i) % 7 !== 6}
            />
          ))}
        </div>
      </section>
      {todayStatus === "홈에서 확인" && (
        <p className="mx-4 mt-4 text-center text-ink-sub">오늘 복약은 홈에서 확인해 주세요.</p>
      )}
      {empty ? (
        <p className="mx-4 mt-4 grid min-h-16 place-items-center text-center text-ink-sub">이 달에 표시할 복약 기록이 없어요.</p>
      ) : (
        <ul className="mx-4 mt-4 grid grid-cols-3 text-center text-base text-ink-sub lg:mx-0">
          <li className="flex flex-col items-center gap-2">
            <DayPlant state="flower" className="h-8 w-7" />다 먹은 날
          </li>
          <li className="flex flex-col items-center gap-2">
            <DayPlant state="soil" className="h-8 w-7" />다 못 먹은 날
          </li>
          <li className="flex flex-col items-center gap-2">
            <GardenFence legend />복약 예정 없음
          </li>
        </ul>
      )}
      {paths.some(Boolean) && (
        <p className="mx-4 mt-4 text-center text-base break-keep text-olive-ink">
          <span className="font-bold underline decoration-2 underline-offset-4">밑줄</span>이 있는 날짜는 복약 기록을 수정할 수 있어요
        </p>
      )}
      {hasEditableInPrevMonth(garden) && (
        <p className="mx-4 mt-2 flex flex-wrap items-center gap-x-2 break-keep text-ink-sub">
          지난달에도 고칠 수 있는 날이 있어요
          <button type="button" disabled={changing} onClick={() => garden.prev_month && onChangeMonth(garden.prev_month)} className="tap font-bold text-olive underline underline-offset-4">
            지난달 보기
          </button>
        </p>
      )}
    </>
  );
}
