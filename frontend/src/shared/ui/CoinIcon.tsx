import { useId } from "react";

// 포인트 동전 아이콘. 옆에서 비스듬히 본 동전처럼 두께(아래 테두리)와 빛 반사를 넣어 입체로 보이게 그림 (REQ-MED-022)
// 글자 옆 장식이라 화면 읽기에서는 숨깁니다.
export default function CoinIcon({ className = "h-6 w-6" }: { className?: string }) {
  const id = useId();
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <defs>
        <radialGradient id={`${id}-face`} cx="38%" cy="32%" r="70%">
          <stop offset="0%" stopColor="#fff3b8" />
          <stop offset="55%" stopColor="#ffd25a" />
          <stop offset="100%" stopColor="#e9a923" />
        </radialGradient>
        <linearGradient id={`${id}-edge`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#c98a14" />
          <stop offset="50%" stopColor="#e2a52a" />
          <stop offset="100%" stopColor="#b97a0e" />
        </linearGradient>
      </defs>
      {/* 동전 두께 */}
      <ellipse cx="16" cy="18.5" rx="13" ry="11.5" fill={`url(#${id}-edge)`} />
      {/* 앞면 */}
      <ellipse cx="16" cy="15" rx="13" ry="11.5" fill={`url(#${id}-face)`} />
      <ellipse cx="16" cy="15" rx="9.6" ry="8.4" fill="none" stroke="#d99a1c" strokeWidth="1.4" />
      <text x="16" y="19.3" textAnchor="middle" fontSize="12" fontWeight="800" fill="#b5770c" fontFamily="system-ui, sans-serif">
        P
      </text>
      {/* 빛 반사 */}
      <ellipse cx="11" cy="9.5" rx="3.4" ry="1.6" fill="#fff" opacity="0.6" transform="rotate(-25 11 9.5)" />
    </svg>
  );
}
