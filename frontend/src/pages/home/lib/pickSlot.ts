// 복약 푸시(REQ-NOTI-002)를 눌러 홈을 열 때 펼칠 칸을 고릅니다. 푸시 주소는 /?date=YYYY-MM-DD&time=HH:MM
// 홈의 한 칸은 같은 끼니·식전/식후 30분 이내 회차를 묶어서, 푸시 시각이 칸의 시각과 다를 수 있습니다.

const DAY = 24 * 60;
const SLOT_GROUP_MINUTES = 30; // 한 칸으로 묶는 범위(명세 5장 /home)

function toMinutes(hhmm: string): number | null {
  const m = /^(\d{2}):(\d{2})$/.exec(hhmm);
  if (!m) return null;
  const h = Number(m[1]);
  const min = Number(m[2]);
  return h < 24 && min < 60 ? h * 60 + min : null;
}

// 자정을 넘는 회차(23:50과 00:10)도 가깝게 보도록 원형으로 잰 분 차이
function gap(a: number, b: number): number {
  const d = Math.abs(a - b) % DAY;
  return Math.min(d, DAY - d);
}

/** 푸시 시각에 맞는 칸의 순번. 같은 시각이 있으면 그 칸, 없으면 30분 안에서 가장 가까운 칸, 맞는 칸이 없으면 null(호출한 쪽이 첫 안 먹은 칸을 엶) */
export function pickSlotIndex(slots: { scheduled_time: string }[], time: string | null): number | null {
  const target = time === null ? null : toMinutes(time);
  if (target === null) return null;
  let best: number | null = null;
  let bestGap = SLOT_GROUP_MINUTES + 1;
  slots.forEach((slot, i) => {
    const at = toMinutes(slot.scheduled_time);
    if (at === null) return;
    const g = gap(at, target);
    if (g < bestGap) {
      best = i;
      bestGap = g;
    }
  });
  return best;
}
