import { flowerLook } from "../model";

// SVG 안에 넣는 꽃송이 하나. (cx, cy)가 꽃 가운데, r이 꽃잎 끝까지 반지름입니다.
// 화단 날짜 칸(작은 그림)처럼 다른 SVG 안에 넣어 쓰려고 <g>만 그립니다.
export default function FlowerHead({ code, cx, cy, r }: { code: string | null | undefined; cx: number; cy: number; r: number }) {
  const look = flowerLook(code);
  if (look.shape === "cup") {
    // 튤립: 위가 갈라진 컵 모양
    const w = r * 0.9;
    return (
      <path
        d={`M${cx - w} ${cy - r * 0.6} L${cx - w * 0.45} ${cy - r * 0.15} L${cx} ${cy - r * 0.75} L${cx + w * 0.45} ${cy - r * 0.15} L${cx + w} ${cy - r * 0.6} C${cx + w} ${cy + r * 0.5} ${cx + w * 0.5} ${cy + r * 0.8} ${cx} ${cy + r * 0.8} C${cx - w * 0.5} ${cy + r * 0.8} ${cx - w} ${cy + r * 0.5} ${cx - w} ${cy - r * 0.6}Z`}
        fill={look.petal}
      />
    );
  }
  const angles = Array.from({ length: look.petals }, (_, i) => (360 / look.petals) * i);
  const len = r * 0.55; // 꽃잎 길이의 절반
  return (
    <g>
      {angles.map((angle) =>
        look.shape === "pointed" ? (
          <path
            key={angle}
            d={`M${cx} ${cy - r} L${cx + r * 0.28} ${cy - r * 0.35} L${cx} ${cy} L${cx - r * 0.28} ${cy - r * 0.35}Z`}
            fill={look.petal}
            transform={`rotate(${angle} ${cx} ${cy})`}
          />
        ) : (
          <ellipse
            key={angle}
            cx={cx}
            cy={cy - r + len}
            rx={r * (look.petals > 6 ? 0.22 : 0.34)}
            ry={len}
            fill={look.petal}
            transform={`rotate(${angle} ${cx} ${cy})`}
          />
        ),
      )}
      <circle cx={cx} cy={cy} r={r * (look.petals > 6 ? 0.4 : 0.3)} fill={look.center} />
    </g>
  );
}
