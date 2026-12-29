// 공공데이터 원문과 맞춰 본 문장(check: verified) 표시 (REQ-VERI-006 2차, 명세 7-1). 복약 가이드에서만 씁니다.

/** 문장 끝 작은 체크. 앞의 줄바꿈 없는 공백(\u00a0)으로 체크만 다음 줄로 떨어지지 않게 합니다. */
export function VerifiedMark() {
  return (
    <>
      {"\u00a0"}
      <span role="img" aria-label="출처 확인됨" className="text-[14px] font-bold text-olive">✓</span>
    </>
  );
}

/** 체크가 무슨 뜻인지 약 카드 위에 한 번만 보여 줍니다. */
export function VerifiedLegend() {
  return (
    <p className="mb-4 text-base break-keep text-ink-sub">
      <span aria-hidden className="font-bold text-olive">✓</span> 공공데이터 원문과 맞춰 본 문장이에요
    </p>
  );
}
