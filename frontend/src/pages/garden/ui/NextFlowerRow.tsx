import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getShopItems } from "@/shared/api/points";
import type { ShopItem } from "@/shared/api/types";
import DayPlant from "./DayPlant";

// 내 화단 `다음에 키울 꽃` (와이어프레임 A-3, REQ-MED-023).
// 꽃을 보는 자리에서 다른 꽃도 키울 수 있다는 걸 알리는 상점 입구. 값은 상점 목록(명세 7-H GET /shop/items)에서 꺼냄.
// 못 불러오면 카드를 숨김 (화단을 보는 데는 없어도 되는 정보)
export default function NextFlowerRow() {
  const [next, setNext] = useState<ShopItem | null>(null);

  useEffect(() => {
    let alive = true;
    getShopItems()
      .then((s) => {
        if (!alive) return;
        const found = s.items.find((i) => (s.next_flower_type_id === null ? i.is_default : i.flower_type_id === s.next_flower_type_id));
        setNext(found ?? null);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  if (!next) return null;
  return (
    <Link
      to="/shop"
      aria-label={`다음에 키울 꽃 ${next.name}, 꽃 상점에서 바꾸기`}
      className="tap flex flex-col items-center justify-center gap-1 px-1 only:col-span-2 hover:text-olive"
    >
      <span className="inline-flex items-center gap-1 text-[15px] font-bold text-olive-ink">
        다음에 키울 꽃
        <svg aria-hidden="true" width="8" height="14" viewBox="0 0 8 14" fill="none">
          <path d="m1.5 2 5 5-5 5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      <DayPlant standalone state="flower" flowerCode={next.code} className="h-16 w-16" />
    </Link>
  );
}
