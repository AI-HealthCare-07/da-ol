// 졸음·어지러움 주의 배지 (이슈 #77). 문구는 서버가 주의사항 원문으로 만든 drowsiness_label 그대로 표시
// C-1 약 카드와 C-2 약 상세가 같이 씀
export default function DrowsinessBadge({ label }: { label: string }) {
  return (
    <span className="inline-block rounded-full bg-whitegold-light px-2 leading-6 text-[14px] font-bold text-sun-ink">
      {label}
    </span>
  );
}
