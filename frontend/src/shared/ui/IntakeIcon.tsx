import pillSprout from "@/shared/assets/pill-sprout.png";

// 한 이미지의 왼쪽은 알약, 오른쪽은 새싹입니다.
export default function IntakeIcon({ taken, className }: { taken: boolean; className: string }) {
  return (
    <svg aria-hidden="true" className={`shrink-0 overflow-hidden ${className}`} viewBox={taken ? "968 84 720 720" : "154 152 620 620"}>
      <image href={pillSprout} width="1774" height="887" />
    </svg>
  );
}
