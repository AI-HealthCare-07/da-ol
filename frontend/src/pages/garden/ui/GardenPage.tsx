import { useEffect, useRef, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/shared/api/client";
import { setHeaderPoints } from "@/shared/lib/headerPoints";
import { useSwipe } from "@/shared/lib/useSwipe";
import HomeGardenNav from "@/shared/ui/HomeGardenNav";
import { getGarden, hasEditableInPrevMonth, pillboxPath, type GardenResponse } from "../api/garden";
import DayPlant from "./DayPlant";
import GardenDayCell from "./GardenDayCell";
import GardenMonthNav from "./GardenMonthNav";
import StreakFairy from "./StreakFairy";
import NextFlowerRow from "./NextFlowerRow";

// A-3 내 화단 (REQ-MED-019, 명세 7-A GET /gardens/me): 달력 칸마다 그날 꽃·빈 흙, 위쪽에 연속 기록·다음 꽃
// 홈 요일 줄에 없는 지난주 날짜 칸을 누르면 그날 약통(홈)으로 이동합니다(GardenDayCell).
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

export default function GardenPage() {
  const navigate = useNavigate();
  const swipe = useSwipe({ onSwipeLeft: () => navigate("/") });
  // 보는 달은 주소 /garden?month=YYYY-MM (없으면 이번 달). 약통에 갔다가 뒤로 와도 보던 달이 열림
  const [params, setParams] = useSearchParams();
  const month = params.get("month") ?? undefined;
  const [garden, setGarden] = useState<GardenResponse | null>(null);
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
  }, [month, retry, setParams]);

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
  }, [month]);

  const changeMonth = (next: string) =>
    setParams(next === garden?.today.slice(0, 7) ? {} : { month: next }, { replace: true });

  return (
    // 아래 여백은 끝까지 내렸을 때 떠 있는 상담 버튼이 그림 설명을 가리지 않을 만큼
    <div className="pb-20" {...swipe}>
      <div className="bg-olive-soft pb-5 lg:mx-4 lg:rounded-[32px] lg:px-2 lg:pt-4">
        <HomeGardenNav current="garden" />
        <header className="mx-4 mt-2 mb-4 flex items-center justify-between">
          <h1 className="text-[30px] font-black leading-tight max-[359px]:text-2xl">내 화단</h1>
          <Link
            to="/stats"
            className="tap inline-flex items-center gap-2 rounded-full bg-white px-4 text-base font-bold text-olive-ink shadow-[0_2px_6px_#4a592a14] hover:bg-leaf-soft active:shadow-none"
          >
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor">
              <rect x="2" y="10" width="4" height="8" rx="2" />
              <rect x="8" y="2" width="4" height="16" rx="2" />
              <rect x="14" y="6" width="4" height="12" rx="2" />
            </svg>
            복약 통계
            <svg aria-hidden="true" width="12" height="16" viewBox="0 0 12 16" fill="none">
              <path d="m3.5 3 5 5-5 5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </Link>
        </header>
        {garden && !error && (
          <div className="mx-4 grid grid-cols-2 divide-x divide-olive/20 rounded-[24px] bg-white/55 py-3 text-center">
            {garden.streak != null && (
              <section className="flex flex-col items-center justify-center gap-1 px-1 text-olive-ink only:col-span-2">
                <h2 className="text-[15px] font-bold">연속 기록</h2>
                <div className="flex flex-wrap items-center justify-center gap-x-3 max-[360px]:gap-x-2">
                  <StreakFairy happy={garden.streak > 0} />
                  <p className="inline-flex items-baseline gap-1 whitespace-nowrap text-[28px] font-extrabold leading-none tracking-tight max-[360px]:text-2xl">
                    <span className="translate-y-[2px]">{garden.streak}</span><span className="text-lg font-bold leading-none">일째</span>
                  </p>
                </div>
              </section>
            )}
            <NextFlowerRow />
          </div>
        )}
      </div>

      <div className="bg-olive-soft lg:mx-4 lg:bg-transparent">
        <div className="rounded-t-[32px] bg-cream pt-4 lg:rounded-none lg:px-2">
          {error ? (
            <LoadStatus error={error} onRetry={() => {
              setError(null);
              setGarden(null);
              setRetry((n) => n + 1);
            }} />
          ) : garden ? (
            <GardenContent garden={garden} onChangeMonth={changeMonth} />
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
      <GardenMonthNav garden={garden} onChange={onChangeMonth} />
      {box && <p className="mx-4 mt-2 break-keep text-ink-sub">지난주 약은 상자 안의 날을 눌러 고칠 수 있어요</p>}
      {hasEditableInPrevMonth(garden) && (
        <p className="mx-4 mt-2 flex flex-wrap items-center gap-x-2 break-keep text-ink-sub">
          지난달에도 고칠 수 있는 날이 있어요
          <button type="button" onClick={() => garden.prev_month && onChangeMonth(garden.prev_month)} className="tap font-bold text-leaf underline underline-offset-4">
            지난달 보기
          </button>
        </p>
      )}
      <section aria-label={`${year}년 ${month}월 화단`} className="mx-4 mt-2 rounded-2xl bg-white py-4 shadow-sm">
        <div aria-hidden="true" className="grid grid-cols-7 text-center text-ink-sub">
          {WEEKDAYS.map((w) => (
            <span key={w}>{w}</span>
          ))}
        </div>
        <div className="mt-2 grid grid-cols-7 gap-y-2">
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
      <ul className="mx-4 mt-2 flex flex-wrap items-end gap-x-6 gap-y-2 text-ink-sub">
        <li className="flex items-end gap-2">
          <DayPlant state="flower" className="h-8 w-7" />다 먹은 날
        </li>
        <li className="flex items-end gap-2">
          <DayPlant state="soil" className="h-8 w-7" />다 못 먹은 날
        </li>
        <li>빈 칸: 약 없는 날</li>
      </ul>
    </>
  );
}
