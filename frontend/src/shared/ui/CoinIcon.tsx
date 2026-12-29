// 포인트 숫자 옆에 표시하는 새싹 무늬 동전 뒷면 (REQ-MED-022)
export default function CoinIcon({ className = "h-6 w-6" }: { className?: string }) {
  return <img src="/icons/coin-back.png" alt="" className={`${className} object-contain`} />;
}
