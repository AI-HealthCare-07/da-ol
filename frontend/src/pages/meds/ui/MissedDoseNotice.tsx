// 놓친 약 안내 (REQ-MED-010, 와이어프레임 C-1·C-2, 12/7 회의 안건 1)
// 끝난 약에 체크하지 않은 회차가 남았을 때만 보임(서버 missed_doses > 0, 필요시 약은 늘 0).
// 끝나는 날을 늘리지 않고, 남은 약을 어떻게 할지는 약사·의사에게 맡깁니다(먹으라·버리라고 하지 않음).
export default function MissedDoseNotice({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <div className="mt-2 rounded-xl bg-whitegold-light p-2 text-base break-keep">
      <p className="font-bold text-sun-ink">약이 {count}회분 남았어요</p>
      <p className="text-ink-sub">남은 약은 약사·의사와 상의하세요</p>
    </div>
  );
}
