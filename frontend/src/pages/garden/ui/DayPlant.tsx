import { FlowerHead } from "@/entities/flower";
import type { DayState } from "../api/garden";

// 날짜 칸 그림: 꽃 / 빈 흙 / 빈 칸. 색은 홈 약통 가운데의 흙·새싹·꽃(pages/home/ui/pillboxScene.ts)과 같습니다.
// 꽃송이는 그날 핀 꽃 종류(flowerCode, 상점에서 고른 '다음에 키울 꽃', MED-023)로 그리고, 없으면 기본 꽃(데이지)입니다.

export default function DayPlant({
  state,
  flowerCode = null,
  className = "h-9 w-8",
}: {
  state: DayState;
  flowerCode?: string | null;
  className?: string;
}) {
  return (
    <svg viewBox="0 0 32 36" className={className} aria-hidden="true">
      {state !== "empty" && (
        <>
          <ellipse cx="16" cy="31" rx="12" ry="4" fill="#9c7354" />
          <ellipse cx="12" cy="30" rx="2.5" ry="1" fill="#ad8463" />
          <ellipse cx="20" cy="32" rx="2" ry="0.9" fill="#8a6447" />
        </>
      )}
      {state === "flower" && (
        <>
          <path d="M16 30V17" stroke="#8cc474" strokeWidth="2" strokeLinecap="round" />
          <path d="M16 27c-1-4-4-5-7-4 1 3 4 5 7 4ZM16 25c1-3 4-4 6-3-1 3-3 4-6 3Z" fill="#8cc474" />
          <FlowerHead code={flowerCode} cx={16} cy={11} r={9.5} />
        </>
      )}
    </svg>
  );
}
