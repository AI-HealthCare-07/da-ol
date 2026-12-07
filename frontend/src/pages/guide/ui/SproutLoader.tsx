// D-2 만드는 중 애니메이션: 캡슐이 벌어지고 그 사이에서 다올 새싹이 자라는 장면 (docs/assets/daol_icon.png 모양).
// 잎을 따로 움직여야 해서 PNG 대신 SVG로 그렸고, CSS는 이 SVG 안에서만 쓰는 클래스(sprout-*)라 다른 화면에 영향을 주지 않습니다.
// 움직임 줄이기 설정이면 다 자란 모습으로 멈춥니다.

const CSS = `
.sprout-left, .sprout-right, .sprout-stem, .sprout-leaf-l, .sprout-leaf-r {
  transform-box: fill-box;
  animation-duration: 3.2s;
  animation-iteration-count: infinite;
  animation-timing-function: ease-in-out;
}
.sprout-left { animation-name: sprout-left; }
.sprout-right { animation-name: sprout-right; }
.sprout-stem { transform-origin: 50% 100%; animation-name: sprout-stem; }
.sprout-leaf-l { transform-origin: 100% 100%; animation-name: sprout-leaf-l; }
.sprout-leaf-r { transform-origin: 0% 100%; animation-name: sprout-leaf-r; }
.sprout-all { animation: sprout-fade 3.2s infinite; }
@keyframes sprout-left { 0%, 10% { transform: translateX(0) } 30%, 100% { transform: translateX(-5px) rotate(-4deg) } }
@keyframes sprout-right { 0%, 10% { transform: translateX(0) } 30%, 100% { transform: translateX(5px) rotate(4deg) } }
@keyframes sprout-stem { 0%, 25% { transform: scaleY(0) } 55%, 100% { transform: scaleY(1) } }
@keyframes sprout-leaf-l { 0%, 50% { transform: scale(0) rotate(30deg) } 70% { transform: scale(1.05) rotate(-3deg) } 78%, 100% { transform: scale(1) rotate(0) } }
@keyframes sprout-leaf-r { 0%, 58% { transform: scale(0) rotate(-30deg) } 78% { transform: scale(1.05) rotate(3deg) } 86%, 100% { transform: scale(1) rotate(0) } }
@keyframes sprout-fade { 0%, 90% { opacity: 1 } 100% { opacity: 0 } }
@media (prefers-reduced-motion: reduce) {
  .sprout-left, .sprout-right, .sprout-stem, .sprout-leaf-l, .sprout-leaf-r, .sprout-all { animation: none; }
}
`;

export default function SproutLoader({ className = "" }: { className?: string }) {
  return (
    <svg viewBox="0 0 200 200" className={className} aria-hidden>
      <style>{CSS}</style>
      <g className="sprout-all">
        {/* 줄기와 잎은 캡슐 뒤에 그려서 벌어진 틈으로 올라오는 것처럼 보이게 */}
        <path className="sprout-stem" d="M100 150 C100 132 101 114 100 98" fill="none" stroke="#5f9f3e" strokeWidth="9" strokeLinecap="round" />
        <g className="sprout-leaf-l">
          <path d="M100 98 C82 98 50 84 42 58 C68 52 94 70 100 98 Z" fill="#6fb04a" />
          <path d="M92 90 C78 84 62 74 54 64" fill="none" stroke="#f3efd8" strokeWidth="3" strokeLinecap="round" />
        </g>
        <g className="sprout-leaf-r">
          <path d="M100 98 C108 68 134 42 166 40 C162 70 132 96 100 98 Z" fill="#6fb04a" />
          <path d="M108 90 C124 80 142 64 156 50" fill="none" stroke="#f3efd8" strokeWidth="3" strokeLinecap="round" />
        </g>
        <path className="sprout-left" d="M97 122 L62 124 A29 29 0 0 0 62 182 L97 180 Z" fill="#3f8a46" />
        <path className="sprout-right" d="M103 122 L138 124 A29 29 0 0 1 138 182 L103 180 Z" fill="#f4b23e" />
      </g>
    </svg>
  );
}
