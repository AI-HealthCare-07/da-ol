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
  const flower = flowerCode === "tulip" || flowerCode === "sunflower" || flowerCode === "poinsettia" ? flowerCode : "daisy";
  const src = `/flowers/front/${bonsai ? "bonsai" : flower}.png`;
  if (standalone) return <img src={src} alt="" className={`${className} object-contain`} />;

  return (
    <span aria-hidden="true" className={`relative block shrink-0 ${className}`}>
      {state === "flower" && bonsai ? (
        // 분재 원본에 포함된 화분과 아래쪽 투명 여백을 감안해 바닥선을 맞춘다.
        <img src={src} alt="" className="absolute bottom-[-1%] h-[86%] w-full object-contain object-bottom" />
      ) : (
        <>
          <img src="/flowers/front/pot.png" alt="" className="absolute bottom-0 left-1/2 w-[63%] -translate-x-1/2" />
          {state === "flower" && (
            <img src={src} alt="" className="absolute bottom-[22%] h-[73%] w-full object-contain object-bottom" />
          )}
        </>
      )}
    </span>
  );
}
