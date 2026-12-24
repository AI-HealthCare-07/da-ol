import { useLayoutEffect, useReducer, useRef } from "react";
import { GardenPage, type GardenResponse } from "@/pages/garden";
import { GardenStats } from "@/pages/stats";
import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";

export default function GardenLayout() {
  // 첫 조회는 화단과 통계를 병렬로 진행하고, 서버 기준일이 바뀔 때만 통계를 다시 연다.
  const [{ garden, statsKey }, setGarden] = useReducer(
    (prev: { garden: GardenResponse | null; statsKey: number }, next: GardenResponse) => ({
      garden: next,
      statsKey: prev.garden && prev.garden.today !== next.today ? prev.statsKey + 1 : prev.statsKey,
    }),
    { garden: null, statsKey: 0 },
  );
  const desktop = useMediaQuery(DESKTOP_QUERY);
  const panel = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const el = panel.current;
    if (!desktop || !el) return;
    // 달의 주 수나 글자 크기에 따라 바뀌는 왼쪽 영역의 실제 높이를 사용합니다.
    const observer = new ResizeObserver(() => {
      el.style.setProperty("--garden-height", `${el.offsetHeight}px`);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [desktop]);

  return (
    <div className="lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:px-4 lg:pb-12">
      {/* 헤더 아래에 고정하되, 화면이 낮으면 범례까지 스크롤한 뒤 고정합니다. */}
      <div ref={panel} className="lg:sticky lg:top-[min(6rem,100dvh_-_var(--garden-height,0px)_-_1rem)]">
        <GardenPage garden={garden} setGarden={setGarden} />
      </div>
      {desktop && <GardenStats key={statsKey} last30Days={garden?.adherence.last_30_days} />}
    </div>
  );
}
