import { useEffect, useState } from "react";

import type { HomeSlot } from "@/shared/api/types";

const MINUTE = 60_000;

// 서버는 30분 이내 묶음의 마지막 시각으로 due를 판단하지만 첫 시각을 표시한다.
// 조회 시점에 날짜를 고정해 시각을 지나도 내일 일정으로 되돌아가지 않게 한다.
function scheduledAt(time: string, loadedAt: number) {
  const date = new Date(loadedAt).toLocaleDateString("sv-SE", { timeZone: "Asia/Seoul" });
  const at = Date.parse(`${date}T${time}:00+09:00`);
  return at < loadedAt - 30 * MINUTE ? at + 24 * 60 * MINUTE : at;
}

export default function NextDose({ slots, loadedAt }: { slots: HomeSlot[]; loadedAt: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const update = () => setNow(Date.now());
    const timer = window.setInterval(update, 15_000);
    document.addEventListener("visibilitychange", update);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);

  // PATCH 뒤에도 next_dose는 이전 값이므로 명세 5장과 같이 남은 첫 due 칸을 찾는다.
  for (const slot of slots) {
    if (slot.slot_status !== "due" || slot.items.every((item) => item.status === "taken")) continue;
    const minutes = Math.ceil((scheduledAt(slot.scheduled_time, loadedAt) - now) / MINUTE);
    if (minutes <= 0) continue;
    const hours = Math.floor(minutes / 60);
    const duration = [hours && `${hours}시간`, minutes % 60 && `${minutes % 60}분`].filter(Boolean).join(" ");
    return (
      <p className="mt-1 text-base font-semibold text-olive-ink">
        {slot.slot_label ?? slot.scheduled_time}까지 {duration}
      </p>
    );
  }
  return null;
}
