// 검증에 걸린 항목(check: fallback) 표시 (명세 7-1 상태 표 "'확인 필요'"). 복약 가이드 항목과 생활습관 카드에서 같이 씁니다.

export default function CheckNotice() {
  return (
    <p className="mt-2 text-[14px] text-sun-ink first:mt-0">
      <strong className="mr-2 rounded-full bg-whitegold-light px-2 leading-6">확인이 필요해요</strong>
      이 부분은 의사·약사에게 확인해 주세요
    </p>
  );
}
