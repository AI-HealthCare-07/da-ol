import { useEffect, useRef, useState } from "react";
import { GardenPage, type GardenResponse } from "@/pages/garden";
import { GardenStats } from "@/pages/stats";
import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";

export default function GardenLayout() {
  const [garden, setGarden] = useState<GardenResponse | null>(null);
  const desktop = useMediaQuery(DESKTOP_QUERY);
  const panel = useRef<HTMLDivElement>(null);
  const [fits, setFits] = useState(false);

  useEffect(() => {
    const el = panel.current;
    if (!desktop || !el) return;
    // 고정 헤더 96px과 하단 여백 16px을 빼고 달력 전체가 보일 때만 고정합니다.
    const measure = () => setFits(el.offsetHeight + 112 <= window.innerHeight);
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [desktop]);

  return (
    <div className="lg:grid lg:grid-cols-2 lg:items-start lg:gap-6 lg:px-4 lg:pb-12">
      <div ref={panel} className={fits ? "lg:sticky lg:top-24" : undefined}>
        <GardenPage garden={garden} setGarden={setGarden} />
      </div>
      {desktop && <GardenStats last30Days={garden?.adherence.last_30_days} />}
    </div>
  );
}
