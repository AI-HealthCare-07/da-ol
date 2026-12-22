import { useSyncExternalStore } from "react";

// 홈 헤더 오른쪽 `포인트 N P` 값 (와이어프레임 공통 레이아웃, REQ-MED-022).
// 헤더(app 층)는 화면 데이터를 모르므로, 포인트를 받은 화면(홈 GET /home, 내 화단 GET /gardens/me)이 여기에 넣고 헤더가 읽습니다.
// 아직 모르면 null → 헤더는 숫자 없이 `포인트`만 보여 줍니다.
let value: number | null = null;
const listeners = new Set<() => void>();

export function setHeaderPoints(next: number | null) {
  if (next === value) return;
  value = next;
  listeners.forEach((l) => l());
}

export function useHeaderPoints(): number | null {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => value,
  );
}
