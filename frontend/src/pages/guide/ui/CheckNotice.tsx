// 검증에 걸린 항목(check: fallback) 표시 (명세 7-1 상태 표). 복약 가이드 항목과 생활습관 카드에서 같이 씁니다.
// - original: 공공데이터 원문으로 바뀐 문장(복약 가이드 주의할 점·부작용 증상). 원문을 그대로 보여 준다는 안내
// - 그 밖: 원문이 없어 고정 문구로 바뀐 문장(병원에 가야 할 증상, 생활습관 금기 카드 등). 의사·약사 확인 안내

export default function CheckNotice({ original = false }: { original?: boolean }) {
  return (
    <p className="mt-2 rounded-xl bg-whitegold-light px-4 py-2 leading-7 break-keep text-sun-ink first:mt-0">
      <strong className="block">{original ? "원문 그대로" : "확인이 필요해요"}</strong>
      {original
        ? "쉬운 말로 정리하지 못해 식약처 원문을 그대로 보여 드려요. 궁금한 부분은 의사·약사에게 물어보세요"
        : "이 부분은 의사·약사에게 확인해 주세요"}
    </p>
  );
}
