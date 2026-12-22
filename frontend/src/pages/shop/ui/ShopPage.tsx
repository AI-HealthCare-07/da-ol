import { useCallback, useEffect, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link } from "react-router";
import CoinIcon from "@/shared/ui/CoinIcon";
import { ApiError } from "@/shared/api/client";
import { getShopItems, purchaseItem, setNextFlower } from "@/shared/api/points";
import type { ShopItem, ShopItemsResponse } from "@/shared/api/types";
import { setHeaderPoints } from "@/shared/lib/headerPoints";

// A-5 꽃 상점 (REQ-MED-023, 명세 7-H). 포인트로 꽃 씨앗을 사고, 가진 꽃 중 '다음에 키울 꽃'을 고릅니다.
// 현금 결제·상품권 교환은 없습니다(NFR-018). 모자라면 버튼을 끄고 부족한 포인트를, 잠긴 상품은 조건을 보여 줍니다.
// 받침이 있으면 앞, 없으면 뒤 조사 ("튤립을", "데이지를")
function josa(word: string, withBatchim: string, without: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return word + (code >= 0 && code <= 11171 && code % 28 !== 0 ? withBatchim : without);
}

function ShopFlower({ item, className }: { item: ShopItem; className: string }) {
  const front = item.code === "pine_bonsai" ? "bonsai" : item.code;
  const useFront = front === "sunflower" || front === "bonsai" || front === "poinsettia";
  return (
    <picture>
      {(item.code === "daisy" || item.code === "tulip") && (
        <source type="image/webp" srcSet={`/flowers/${item.code}.webp`} />
      )}
      {useFront && <source type="image/png" srcSet={`/flowers/front/${front}.png`} />}
      <img src={item.image_path} alt="" className={`${className} object-contain ${useFront ? "p-3" : ""}`} />
    </picture>
  );
}

function HolidayTrim() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 flex justify-between">
      {[false, true].map((right) => (
        <svg key={String(right)} viewBox="0 0 64 84" className={`w-[30%] max-w-16 ${right ? "-scale-x-100" : ""}`}>
          <g fill="none" strokeLinecap="round">
            <path d="M0 0Q8 19 6 44M0 0Q24 12 46 6" stroke="var(--color-olive)" strokeWidth="3" />
            <path d="M8 23l7 10M7 32l-6 7M6 39l3 7M20 6l10 9M30 8l7-6M40 7l8 4" stroke="#97a65e" strokeWidth="4" />
            <path d="M5 17l-4 9M8 14l13 12M13 5l12-4M12 8l14 10" stroke="var(--color-olive-ink)" strokeWidth="4" />
            <path d="M23 43v12m-5-9 10 6m0-6-10 6" stroke="#d3dbaf" strokeWidth="1.8" />
          </g>
          <circle cx="12" cy="12" r="5" fill="#b63e42" />
          <circle cx="21" cy="12" r="4" fill="#e46459" />
          <circle cx="16" cy="19" r="4.5" fill="#d74b49" />
          <circle cx="42" cy="24" r="2" fill="#dfbd73" />
          <circle cx="10" cy="70" r="2.5" fill="var(--color-olive-soft)" />
        </svg>
      ))}
    </div>
  );
}

export default function ShopPage() {
  const [shop, setShop] = useState<ShopItemsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null); // 구매·고르기 결과 한 줄
  const [confirm, setConfirm] = useState<ShopItem | null>(null); // 구매 확인 팝업에 띄운 상품
  const [purchasedId, setPurchasedId] = useState<number | null>(null);
  const [sending, setSending] = useState(false);

  const load = useCallback(() => {
    getShopItems()
      .then((s) => {
        setShop(s);
        setHeaderPoints(s.point_balance);
        setError(null);
      })
      .catch(() => setError("상점을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
  }, []);

  useEffect(load, [load]);

  // 구매 확인 팝업은 Escape로도 닫음 (회원탈퇴·대화 지우기 팝업과 같음). 사는 중에는 닫지 않음
  useEffect(() => {
    if (!confirm) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !sending) setConfirm(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirm, sending]);

  const buy = async () => {
    if (!confirm) return;
    setSending(true);
    try {
      const result = await purchaseItem(confirm.flower_type_id);
      setNotice(`${josa(confirm.name, "을", "를")} 샀어요. [다음에 키우기]를 누르면 다음 꽃부터 이 꽃이 피어요`);
      setPurchasedId(confirm.flower_type_id);
      setHeaderPoints(result.point_balance);
    } catch (err) {
      // 그사이 포인트가 바뀌었거나 이미 산 경우 등(409): 서버 문구를 보여 주고 목록을 새로 받음
      setNotice(err instanceof ApiError ? err.message : "사지 못했어요. 다시 시도해 주세요");
    } finally {
      setSending(false);
      setConfirm(null);
      load();
    }
  };

  const pick = async (item: ShopItem) => {
    setSending(true);
    try {
      await setNextFlower(item.is_default ? null : item.flower_type_id);
      setNotice(`다음에 피는 꽃부터 ${josa(item.name, "이", "가")} 피어요`);
    } catch (err) {
      setNotice(err instanceof ApiError ? (err.fields?.flower_type_id ?? err.message) : "고르지 못했어요. 다시 시도해 주세요");
    } finally {
      setSending(false);
      load();
    }
  };

  if (error) {
    return <LoadStatus error={error} onRetry={() => {
      setError(null);
      setShop(null);
      load();
    }} />;
  }
  if (!shop) return <LoadStatus />;

  const isNext = (item: ShopItem) => (shop.next_flower_type_id === null ? item.is_default : item.flower_type_id === shop.next_flower_type_id);

  return (
    <div className="px-4 pt-2">
      <section className="flex items-center gap-2 rounded-2xl bg-white px-3 py-2 sm:gap-4">
        <CoinIcon className="size-16 shrink-0 sm:size-20" />
        <div className="min-w-0 flex-1 break-words">
          <p className="text-[15px] text-ink-sub">내 포인트</p>
          <p className={`text-2xl font-bold ${shop.point_balance < 0 ? "text-sun-ink" : "text-olive-ink"}`}>{shop.point_balance}P</p>
        </div>
        <Link to="/points" className="tap flex shrink-0 items-center rounded-xl border-[1.5px] border-line px-3 text-[15px] font-bold">
          포인트 내역
        </Link>
      </section>
      <p className="mt-3 text-[15px] text-ink-sub">하루 약을 다 먹어 꽃이 피면 5P가 쌓여요. 포인트는 꽃 상점에서만 써요.</p>

      {notice && (
        <p role="status" className="mt-3 rounded-xl bg-olive-soft px-4 py-3 text-[15px] text-ink">
          {notice}
        </p>
      )}

      <ul className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-3">
        {shop.items.map((item) => (
          <li
            key={item.flower_type_id}
            className={`relative flex flex-col overflow-hidden rounded-2xl p-3 ${item.code === "poinsettia"
              ? "bg-linear-to-b from-[#fff3dc] to-[#fffdf7] ring-1 ring-inset ring-[#ecd6b5]"
              : "bg-white"}`}
          >
            {item.code === "poinsettia" && <HolidayTrim />}
            <div className="relative">
              <ShopFlower item={item} className={`mx-auto h-24 w-24 ${item.flower_type_id === purchasedId ? "flower-purchased" : ""} ${item.lock_reason && item.code !== "poinsettia" ? "opacity-40" : ""}`} />
              {item.lock_reason && item.code !== "poinsettia" && (
                <span className="absolute right-0 top-0 rounded-full bg-cream px-2 text-[13px] font-bold text-ink-sub">잠금</span>
              )}
            </div>
            <p className="mt-2 text-lg font-bold">{item.name}</p>
            <p className="text-[15px] text-ink-sub">
              {item.is_default ? "기본 꽃" : `${item.price_points}P`}
              {item.code === "poinsettia" && !item.lock_reason && " · 12월 한정"}
            </p>

            <div className="mt-auto pt-3">
              {item.owned ? (
                isNext(item) ? (
                  <p className="tap flex items-center justify-center rounded-xl bg-olive-soft text-[15px] font-bold text-olive-ink">키우는 중</p>
                ) : (
                  <button
                    type="button"
                    className="tap w-full rounded-xl border-[1.5px] border-olive text-[15px] font-bold text-olive-ink"
                    disabled={sending}
                    onClick={() => pick(item)}
                  >
                    다음에 키우기
                  </button>
                )
              ) : (
                <>
                  {/* 못 사는 이유는 버튼 위에. 버튼은 카드 맨 아래(mt-auto)라 줄마다 위치가 같음 */}
                  {item.lock_reason ? (
                    <p className="mb-1 text-[13px] text-ink-sub">{item.lock_reason}</p>
                  ) : (
                    item.points_short > 0 && <p className="mb-1 text-[13px] text-sun-ink">{item.points_short}P 부족해요</p>
                  )}
                  <button
                    type="button"
                    className="tap w-full rounded-xl bg-olive text-[15px] font-bold text-white disabled:bg-line disabled:text-ink-sub"
                    disabled={!item.purchasable || sending}
                    onClick={() => setConfirm(item)}
                  >
                    사기
                  </button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>

      {confirm && (
        <div className="fixed inset-0 z-20 flex items-end justify-center bg-black/30 sm:items-center" onClick={() => !sending && setConfirm(null)}>
          <div
            role="dialog"
            aria-modal="true"
            aria-label="꽃 사기"
            className="w-full max-w-[480px] rounded-t-3xl bg-white px-4 py-6 sm:rounded-3xl"
            onClick={(e) => e.stopPropagation()}
          >
            <ShopFlower item={confirm} className="mx-auto h-20 w-20" />
            <h2 className="mt-2 text-center text-xl font-bold">{josa(confirm.name, "을", "를")} 살까요?</h2>
            <p className="mt-2 text-center text-ink-sub">
              {confirm.price_points}P를 써요 · 남는 포인트 {shop.point_balance - (confirm.price_points ?? 0)}P
            </p>
            <div className="mt-6 grid grid-cols-2 gap-2">
              <button type="button" className="tap rounded-xl border-[1.5px] border-line bg-white text-lg font-bold" onClick={() => setConfirm(null)} disabled={sending}>
                취소
              </button>
              <button type="button" className="tap rounded-xl bg-olive text-lg font-bold text-white" onClick={buy} disabled={sending}>
                {sending ? "사는 중..." : "살게요"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
