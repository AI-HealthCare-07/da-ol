import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getShopItems } from "@/shared/api/points";
import type { ShopItem } from "@/shared/api/types";
import DayPlant from "./DayPlant";

// 내 화단 `다음에 키울 꽃: 데이지 [바꾸기]` (와이어프레임 A-3, REQ-MED-023).
// 꽃을 보는 자리에서 다른 꽃도 키울 수 있다는 걸 알리는 상점 입구. 값은 상점 목록(명세 7-H GET /shop/items)에서 꺼냄.
// 못 불러오면 줄을 숨김 (화단을 보는 데는 없어도 되는 정보)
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
    <div className="mx-4 mt-4 flex items-center justify-between gap-2 rounded-2xl bg-white px-4 py-2">
      <p className="flex items-center gap-2 text-[17px]">
        <DayPlant standalone state="flower" flowerCode={next.code} className="h-8 w-8" />
        <span>
          다음에 키울 꽃 <span className="font-bold">{next.name}</span>
        </span>
      </p>
      <Link to="/shop" className="tap flex items-center rounded-xl border-[1.5px] border-leaf px-4 text-[15px] font-bold text-leaf">
        바꾸기
      </Link>
    </div>
  );
}
