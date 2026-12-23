import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getShopItems } from "@/shared/api/points";
import type { ShopItem } from "@/shared/api/types";
import DayPlant from "./DayPlant";

// 내 화단 `다음에 키울 꽃` (와이어프레임 A-3, REQ-MED-023).
// 꽃을 보는 자리에서 다른 꽃도 키울 수 있다는 걸 알리는 상점 입구. 값은 상점 목록(명세 7-H GET /shop/items)에서 꺼냄.
// 못 불러오면 같은 크기로 상점 링크를 유지합니다.
export default function NextFlowerRow() {
  const [next, setNext] = useState<ShopItem | null>();

  useEffect(() => {
    let alive = true;
    getShopItems()
      .then((s) => {
        if (!alive) return;
        const found = s.items.find((i) => (s.next_flower_type_id === null ? i.is_default : i.flower_type_id === s.next_flower_type_id));
        setNext(found ?? null);
      })
      .catch(() => { if (alive) setNext(null); });
    return () => {
      alive = false;
    };
  }, []);

  if (next === undefined) return <span role="status" className="grid h-24 place-items-center text-ink-sub only:col-span-2">불러오는 중…</span>;
  return (
    <Link
      to="/shop"
      aria-label={next ? `다음에 키울 꽃 ${next.name}, 꽃 상점에서 바꾸기` : "꽃 상점에서 확인하기"}
      className="tap relative isolate flex flex-col items-center justify-center gap-2 rounded-2xl px-2 only:col-span-2
        before:absolute before:inset-x-1.5 before:-inset-y-0.5 before:-z-10 before:rounded-xl
        lg:before:inset-x-2 lg:before:-inset-y-2 hover:before:bg-leaf-soft active:before:bg-olive-soft"
    >
      <span className="text-base font-bold text-olive-ink">다음에 키울 꽃</span>
      {next ? (
        <span className="flex min-h-16 items-center justify-center gap-2">
          <DayPlant standalone state="flower" flowerCode={next.code} className="size-13 shrink-0 lg:size-16" />
          <span className="flex flex-col items-center gap-1">
            <span className="break-keep text-base font-bold text-ink">{next.name}</span>
            <span className="inline-flex items-center gap-1 text-base font-semibold text-olive">
              바꾸기
              <svg aria-hidden="true" width="8" height="14" viewBox="0 0 8 14" fill="none">
                <path d="m1.5 2 5 5-5 5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </span>
          </span>
        </span>
      ) : (
        <span className="grid h-16 place-items-center text-olive-ink">상점에서 확인</span>
      )}
    </Link>
  );
}
