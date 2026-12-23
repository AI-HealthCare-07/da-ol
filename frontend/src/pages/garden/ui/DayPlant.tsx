import { FlowerFront } from "@/entities/flower";
import type { DayState } from "../api/garden";

export default function DayPlant({
  state,
  flowerCode = null,
  standalone = false,
  className = "h-12 w-11 max-w-full",
}: {
  state: DayState;
  flowerCode?: string | null;
  standalone?: boolean;
  className?: string;
}) {
  if (state === "empty") return <span aria-hidden="true" className={className} />;

  const bonsai = flowerCode === "pine_bonsai";
  if (standalone) return <FlowerFront code={flowerCode} className={`${className} object-contain`} />;

  return (
    <span aria-hidden="true" className={`relative block shrink-0 ${className}`}>
      {state === "flower" && bonsai ? (
        // 분재 원본에 포함된 화분과 아래쪽 투명 여백을 감안해 바닥선을 맞춘다.
        <FlowerFront code={flowerCode} className="absolute bottom-[-1%] h-[86%] w-full object-contain object-bottom" />
      ) : (
        <>
          <img src="/flowers/front/pot.png" alt="" className="absolute bottom-0 left-1/2 w-[63%] -translate-x-1/2" />
          {state === "flower" && (
            <FlowerFront
              code={flowerCode}
              className={`absolute h-[73%] w-full object-contain object-bottom ${flowerCode === "orchid" ? "bottom-[12%]" : "bottom-[22%]"}`}
            />
          )}
        </>
      )}
    </span>
  );
}
