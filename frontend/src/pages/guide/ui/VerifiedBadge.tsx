// 출처가 확인된 항목(check: verified) 표시 (명세 7-1 check 비고, REQ-VERI-006 2차). 복약 가이드 항목에서만 씁니다.
// 검증을 통과하고 출처가 모두 그 약의 공공데이터인 문장입니다. 출처 이름은 화면 아래 출처 목록에 있습니다.

export default function VerifiedBadge() {
  return (
    <p className="mt-1 text-[13px] text-leaf">
      <span className="rounded-full bg-leaf-soft px-2 py-0.5 font-bold">출처 확인됨</span>
    </p>
  );
}
