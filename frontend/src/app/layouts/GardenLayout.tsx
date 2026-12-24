import { useLayoutEffect, useRef, useState } from "react";
import { GardenPage, type GardenResponse } from "@/pages/garden";
import { GardenStats } from "@/pages/stats";
import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";

export default function GardenLayout() {
  const [garden, setGarden] = useState<GardenResponse | null>(null);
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
      {desktop && <GardenStats last30Days={garden?.adherence.last_30_days} />}
    </div>
  );
}
