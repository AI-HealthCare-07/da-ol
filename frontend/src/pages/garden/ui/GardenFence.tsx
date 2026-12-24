// 삼면도에서 정면만 표시한다. 화분 그림 아래의 투명 여백은 달력과 범례에서 각각 약 2px, 1.4px이다.
export default function GardenFence({ legend = false }: { legend?: boolean }) {
  return (
    <span aria-hidden="true" className={`flex items-end justify-center ${legend ? "h-8 pb-[1.4px]" : "h-11 pb-0.5 short-screen:h-8 short-screen:pb-[1.4px]"}`}>
      <svg viewBox="121 158 641 439" className="h-auto w-6 overflow-hidden saturate-[.45]">
        <image href="/flowers/front/fence.png" width="2172" height="724" />
      </svg>
    </span>
  );
}
