import { useRef, type TouchEvent } from "react";

const MIN_X = 60; // 이만큼(px) 옆으로 밀어야 넘김
const MIN_VERTICAL = 12; // 손을 댈 때의 작은 흔들림은 무시

interface Handlers {
  onSwipeLeft?: () => void;
  onSwipeRight?: () => void;
  cancelOnVerticalMove?: boolean;
}

// 홈 ↔ 내 화단 옆으로 넘기기 (와이어프레임 A-2·A-3). 세로 스크롤과 두 손가락 확대는 넘기기로 보지 않습니다.
export function useSwipe({ onSwipeLeft, onSwipeRight, cancelOnVerticalMove }: Handlers) {
  const start = useRef<{ x: number; y: number } | null>(null);
  const cancelIfVertical = (e: TouchEvent) => {
    const from = start.current;
    if (!from) return;
    const t = e.touches[0];
    const dy = Math.abs(t.clientY - from.y);
    // 세로로 스크롤한 뒤 옆으로 꺾어도 이번 터치로는 화면을 넘기지 않는다.
    if (dy >= MIN_VERTICAL && dy >= Math.abs(t.clientX - from.x)) start.current = null;
  };
  return {
    onTouchStart: (e: TouchEvent) => {
      const t = e.touches[0];
      start.current = e.touches.length === 1 ? { x: t.clientX, y: t.clientY } : null;
    },
    onTouchMove: cancelOnVerticalMove ? cancelIfVertical : undefined,
    onTouchEnd: (e: TouchEvent) => {
      const from = start.current;
      start.current = null;
      if (!from) return;
      const t = e.changedTouches[0];
      const dx = t.clientX - from.x;
      if (Math.abs(dx) < MIN_X || Math.abs(dx) < Math.abs(t.clientY - from.y) * 2) return;
      if (dx > 0) onSwipeRight?.();
      else onSwipeLeft?.();
    },
    onTouchCancel: () => {
      start.current = null;
    },
  };
}
