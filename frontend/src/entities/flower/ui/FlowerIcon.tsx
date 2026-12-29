import FlowerHead from "./FlowerHead";

// 줄기·잎이 있는 꽃 아이콘 (글자 옆 장식). 헤더 `꽃 상점`, 내 화단 `다음에 키울 꽃` 줄에서 씀. 화면 읽기에서는 숨김
export default function FlowerIcon({ code, className = "h-6 w-6" }: { code: string | null | undefined; className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <path d="M16 15 V29" stroke="#7fb069" strokeWidth="2.4" strokeLinecap="round" />
      <ellipse cx="11.5" cy="23" rx="4" ry="2" fill="#8cc474" transform="rotate(-30 11.5 23)" />
      <ellipse cx="20.5" cy="21.5" rx="4" ry="2" fill="#8cc474" transform="rotate(30 20.5 21.5)" />
      <FlowerHead code={code} cx={16} cy={10} r={8} />
    </svg>
  );
}
