import CoinIcon from "@/shared/ui/CoinIcon";
import { useCallback, useEffect, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link } from "react-router";
import { getPoints } from "@/shared/api/points";
import type { PointReason, PointsResponse } from "@/shared/api/types";
import { setHeaderPoints } from "@/shared/lib/headerPoints";

// A-6 포인트 내역 (REQ-MED-022, 명세 7-H). 홈 헤더 오른쪽 `포인트`로 들어옵니다.
// 지금 포인트 + 적립(하루 꽃 5P)·사용(상점) 내역 최근 50개. 문구는 숫자와 사실만 쓰고 복용을 다그치지 않습니다.
const REASON_LABEL: Record<PointReason, string> = {
  flower_complete: "꽃 완성",
  flower_cancel: "꽃 취소",
  streak_bonus: "연속 기록 보너스",
  shop_purchase: "상점 구매",
  demo_grant: "둘러보기 시작 포인트",
};

function dateLabel(ymd: string): string {
  const [year, m, d] = ymd.split("-").map(Number);
  return `${year}년 ${m}월 ${d}일`;
}

export default function PointsPage() {
  const [points, setPoints] = useState<PointsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    getPoints()
      .then((p) => {
        setPoints(p);
        setHeaderPoints(p.point_balance);
        setError(null);
      })
      .catch(() => setError("포인트 내역을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
  }, []);

  useEffect(load, [load]);

  if (error) {
    return <LoadStatus error={error} onRetry={() => {
      setError(null);
      setPoints(null);
      load();
    }} />;
  }
  if (!points) return <LoadStatus />;

  return (
    <div className="px-4 pt-2 pb-6 lg:split-layout">
      <div className="lg:sticky-summary">
        <section className="flex flex-wrap items-center gap-2 rounded-3xl bg-olive-soft p-4 sm:gap-4 lg:max-xl:gap-1">
          <CoinIcon className="size-16 shrink-0 sm:size-20 lg:max-xl:size-14" />
          <div className="grow">
            <p className="text-base font-bold text-olive-ink">내 포인트</p>
            <p className={`whitespace-nowrap text-[28px] font-extrabold leading-tight tabular-nums ${points.point_balance < 0 ? "text-sun-ink" : "text-olive-ink"}`}>{points.point_balance}P</p>
          </div>
          <Link to="/shop" className="tap ml-auto flex shrink-0 items-center justify-center rounded-full bg-white px-4 text-base font-bold text-olive-ink shadow-card hover:bg-leaf-soft">
            꽃 상점
          </Link>
        </section>
        <p className="mt-4 break-keep text-base leading-relaxed text-ink-sub">
          하루 약을 다 먹어 꽃이 피면 5P가 쌓이고, 체크를 풀어 꽃이 지면 받은 5P가 빠져요. 지난 날짜를 고쳐 핀 꽃은 포인트가 없어요.
        </p>
      </div>
      <div className="min-w-0">
        <h2 className="mt-6 text-xl font-bold text-olive-ink lg:mt-0">내역</h2>
        {points.logs.length === 0 ? (
          <p className="mt-2 rounded-3xl bg-white px-4 py-6 text-center text-ink-sub shadow-card">아직 내역이 없어요</p>
        ) : (
          <ul className="mt-2 divide-y divide-line rounded-3xl bg-white px-4 shadow-card">
            {points.logs.map((log) => (
              <li key={log.point_log_id} className="flex flex-wrap items-center justify-between gap-2 py-4">
                <div className="min-w-0 flex-[1_1_8rem]">
                  <p className="break-keep text-lg font-bold [overflow-wrap:anywhere]">
                    {REASON_LABEL[log.reason]}
                    {log.item_name ? ` · ${log.item_name}` : ""}
                  </p>
                  <time dateTime={log.date} className="mt-1 block break-keep text-base text-ink-sub">{dateLabel(log.date)}</time>
                </div>
                <div className="ml-auto shrink-0 whitespace-nowrap text-right tabular-nums">
                  <p className={`text-xl font-extrabold ${log.amount > 0 ? "text-olive" : "text-sun-ink"}`}>
                    {log.amount > 0 ? "+" : ""}
                    {log.amount}P
                  </p>
                  <p className="mt-1 text-base text-ink-sub">남은 {log.balance_after}P</p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
