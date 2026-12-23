import { useCallback, useEffect, useRef, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link } from "react-router";
import CoinIcon from "@/shared/ui/CoinIcon";
import { ApiError } from "@/shared/api/client";
import { getShopItems, purchaseItem, setNextFlower } from "@/shared/api/points";
import type { ShopItem, ShopItemsResponse } from "@/shared/api/types";
import { setHeaderPoints } from "@/shared/lib/headerPoints";

// A-5 꽃 상점 (REQ-MED-023, 명세 7-H). 포인트로 꽃 씨앗을 사고, 가진 꽃 중 '다음에 키울 꽃'을 고릅니다.
// 시연용 난초는 서버 상품 ID가 없어 구매하거나 선택할 수 없습니다.
const orchid = {
  code: "orchid", name: "난초", image_path: "/flowers/front/orchid-bare.png",
  flower_type_id: null, price_points: 500, owned: false, purchasable: false,
  lock_reason: "연속 기록 5일 필요",
} as const;
type DisplayItem = ShopItem | typeof orchid;

const descriptions: Record<string, string> = {
  daisy: "작은 행복이 모여 환하게 피어났어요.",
  tulip: "오늘도 당신의 하루를 응원해요.",
  sunflower: "매일 햇살을 향해 고개를 들어요.",
  orchid: "기다림 끝에 피어나는 우아한 아름다움이에요.",
  pine_bonsai: "한결같은 마음으로 사계절을 함께해요.",
  poinsettia: "따뜻한 겨울을 선물하는 특별한 꽃이에요.",
};

function lockReason(item: DisplayItem) {
  if (item.owned) return null;
  return item.code === "pine_bonsai" && item.lock_reason ? "연속 기록 10일 필요" : item.lock_reason;
}

// 받침이 있으면 앞, 없으면 뒤 조사 ("튤립을", "데이지를")
function josa(word: string, withBatchim: string, without: string): string {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  return word + (code >= 0 && code <= 11171 && code % 28 !== 0 ? withBatchim : without);
}

function ShopFlower({ item, className }: { item: DisplayItem; className: string }) {
  if (item.code === "orchid") {
    return <img src={item.image_path} alt="" className={`${className} translate-y-[7%] object-contain`} />;
  }
  if (item.code === "poinsettia") {
    // 삼면도 원본에서 왼쪽 정면만 표시합니다.
    return (
      <svg aria-hidden="true" viewBox="187 79 484 564" className={`${className} p-3 overflow-hidden`}>
        <svg x="187" y="79" width="484" height="564" overflow="hidden">
          <image href="/flowers/poinsettia-views.png" x="-187" y="-79" width="2172" height="724" />
        </svg>
      </svg>
    );
  }
  const front = item.code === "pine_bonsai" ? "bonsai" : item.code;
  const useFront = front === "sunflower" || front === "bonsai";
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

function Price({ item }: { item: DisplayItem }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <CoinIcon />
      <span className="translate-y-[2px] tabular-nums">{item.price_points?.toLocaleString("ko-KR")}<span className="sr-only">포인트</span></span>
    </span>
  );
}

function LockIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="4" y="10" width="16" height="12" rx="4" />
      <path d="M7 10V7a5 5 0 0 1 10 0v3M12 15v3" strokeLinecap="round" />
    </svg>
  );
}

function ownedLabel(item: DisplayItem, selected: boolean) {
  if (item.code === "pine_bonsai") return "보유 중";
  if (!selected) return "키우기";
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap @max-[136px]:gap-1">
      <svg aria-hidden="true" className="size-[1.25em] shrink-0 @max-[136px]:size-[1em]" viewBox="0 0 24 24" fill="none">
        <path d="M3.5 12.5 9.5 18 20.5 6" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      키우는 중
    </span>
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
  const [notice, setNotice] = useState<{ message: string; purchased?: boolean; hint?: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => {
    if (!picked || loading || error) return;
    const timer = window.setTimeout(() => setPicked(null), 3500);
    return () => window.clearTimeout(timer);
  }, [picked, loading, error]);

  const [detailCode, setDetailCode] = useState<string | null>(null);
  const detail = shop?.items.find((item) => item.code === detailCode)
    ?? (detailCode === orchid.code ? orchid : null);
  const dialog = useRef<HTMLDialogElement>(null);
  const detailTrigger = useRef<HTMLButtonElement>(null);
  const [purchasedId, setPurchasedId] = useState<number | null>(null);
  const [sending, setSending] = useState(false);

  const latestLoad = useRef(0);
  const load = useCallback(() => {
    const request = ++latestLoad.current;
    getShopItems()
      .then((s) => {
        if (request !== latestLoad.current) return;
        setShop(s);
        setHeaderPoints(s.point_balance);
        setError(null);
      })
      .catch(() => {
        if (request === latestLoad.current) setError("상점을 불러오지 못했어요. 잠시 후 다시 시도해 주세요");
      })
      .finally(() => {
        if (request === latestLoad.current) setLoading(false);
      });
  }, []);

  useEffect(load, [load]);

  const refresh = () => {
    setLoading(true);
    load();
  };

  const detailOpen = !!detail;
  useEffect(() => {
    const panel = dialog.current;
    if (!panel || !detailOpen) return;
    const trigger = detailTrigger.current;
    panel.showModal();
    return () => {
      panel.close();
      trigger?.focus({ preventScroll: true });
    };
  }, [detailOpen]);

  const buy = async (confirm: ShopItem) => {
    if (!confirm.purchasable || sending) return;
    setPicked(null);
    setSending(true);
    try {
      const result = await purchaseItem(confirm.flower_type_id);
      const message = `${josa(confirm.name, "을", "를")} 구매했어요.`;
      setNotice({ message, purchased: true, hint: confirm.code === "pine_bonsai" ? undefined : "‘키우기’를 눌러 선택하세요." });
      setPurchasedId(confirm.flower_type_id);
      // 목록 재조회 전에도 구매 응답의 잔액과 보유 상태를 함께 반영합니다.
      setShop((current) => current && ({
        ...current,
        point_balance: result.point_balance,
        items: current.items.map((item) => {
          if (item.flower_type_id === result.flower_type_id) {
            return { ...item, owned: true, purchasable: false, points_short: 0 };
          }
          if (item.owned || item.price_points === null) return item;
          const short = Math.max(0, item.price_points - result.point_balance);
          return { ...item, points_short: short, purchasable: item.purchasable && short === 0 };
        }),
      }));
      setHeaderPoints(result.point_balance);
    } catch (err) {
      // 그사이 포인트가 바뀌었거나 이미 산 경우 등(409): 서버 문구를 보여 주고 목록을 새로 받음
      setNotice({ message: err instanceof ApiError ? err.message : "사지 못했어요. 다시 시도해 주세요" });
    } finally {
      setSending(false);
      setDetailCode(null);
      refresh();
    }
  };

  const pick = async (item: ShopItem) => {
    setPicked(null);
    setSending(true);
    try {
      const result = await setNextFlower(item.is_default ? null : item.flower_type_id);
      setShop((current) => current && { ...current, next_flower_type_id: result.next_flower_type_id });
      setNotice(null);
      setPicked(`다음부터 ${josa(item.name, "을", "를")} 키워요.`);
    } catch (err) {
      setNotice({ message: err instanceof ApiError ? (err.fields?.flower_type_id ?? err.message) : "고르지 못했어요. 다시 시도해 주세요" });
    } finally {
      setSending(false);
      setDetailCode(null);
      refresh();
    }
  };

  if (!shop) return error && !loading ? <LoadStatus error={error} onRetry={refresh} /> : <LoadStatus />;

  const nextId = shop.next_flower_type_id;
  const isNext = (item: DisplayItem) => item.flower_type_id !== null && (nextId === null ? item.is_default : item.flower_type_id === nextId);

  const seasonal = shop.items.filter((item) => item.code === "poinsettia");
  const regular: DisplayItem[] = shop.items.filter((item) => item.code !== "poinsettia");
  if (!shop.items.some((item) => item.code === "orchid")) regular.splice(3, 0, orchid);
  const reason = detail && lockReason(detail);
  const showStreak = reason && (detail?.code === "orchid" || detail?.code === "pine_bonsai");
  const pointsShort = detail?.flower_type_id != null ? detail.points_short : 0;
  const canPick = detail?.owned && detail.code !== "pine_bonsai" && !isNext(detail);

  const renderItem = (item: DisplayItem) => {
    const holiday = item.code === "poinsettia";
    const locked = lockReason(item);
    const labelStyle = item.owned
      ? isNext(item)
        ? "bg-olive text-white"
        : item.code === "pine_bonsai"
          ? "bg-olive-soft text-olive-ink"
          : "bg-white text-olive-ink ring-1 ring-inset ring-olive"
      : holiday
        ? "bg-[#973e36]/10 text-[#87362f]"
        : "bg-leaf-soft text-olive-ink";
    return (
      <li key={item.code} className={holiday ? "col-span-full" : ""}>
        <button
          type="button"
          aria-haspopup="dialog"
          onClick={(event) => {
            detailTrigger.current = event.currentTarget;
            setDetailCode(item.code);
          }}
          className={`tap relative isolate w-full items-center overflow-hidden rounded-3xl p-4 text-center shadow-card hover:ring-2 hover:ring-inset hover:ring-olive-line ${holiday
            ? "grid grid-cols-[42%_1fr] gap-x-2 bg-linear-to-b from-whitegold-light to-cream ring-1 ring-inset ring-whitegold"
            : "flex h-full flex-col bg-white max-[360px]:px-2"}`}
        >
          {holiday && <HolidayTrim />}
          {locked && !holiday && (
            <span className="absolute right-2 top-2 z-10 rounded-full bg-surface-muted p-1.5 text-ink-sub">
              <LockIcon /><span className="sr-only">잠금</span>
            </span>
          )}
          <span className={`relative block w-full ${holiday ? "row-span-2" : ""}`}>
            <ShopFlower item={item} className={`mx-auto ${holiday ? "h-36 w-full sm:h-44" : "size-28 max-w-full"} ${item.flower_type_id !== null && item.flower_type_id === purchasedId ? "flower-purchased" : ""} ${locked && !holiday ? "opacity-60" : ""}`} />
          </span>
          <span className="relative mb-4 mt-1 flex flex-col items-center gap-1 text-lg font-bold">
            {holiday && <span className="rounded-full bg-[#973e36] px-3 py-1 text-sm text-white">시즌 한정</span>}
            {item.name}
            {holiday && <span className="text-sm font-medium text-ink-sub">{locked || "12월 한정"}</span>}
          </span>
          <span className={`@container relative mx-auto flex min-h-12 w-full max-w-56 items-center justify-center rounded-full font-bold ${labelStyle} ${holiday ? "" : "mt-auto"}`}>
            {item.owned ? ownedLabel(item, isNext(item)) : <Price item={item} />}
          </span>
        </button>
      </li>
    );
  };

  return (
    <div className="px-4 pt-2 lg:split-layout">
      {picked && !error && (
        <p role="status" className="pointer-events-none fixed top-20 right-0 left-[var(--app-side,0px)] z-20 mx-auto w-fit max-w-[90%] rounded-full bg-olive-ink px-5 py-3 font-bold text-white shadow-md">
          {picked}
        </p>
      )}
      <div className="min-w-0 lg:sticky lg:top-6">
        <section className="flex flex-wrap items-center justify-center gap-2 rounded-3xl bg-olive-soft p-4 sm:gap-4 lg:max-xl:gap-1">
          <CoinIcon className="size-16 shrink-0 sm:size-20 lg:max-xl:size-14" />
          <div className="grow-[100] whitespace-nowrap">
            <p className="text-base font-bold text-olive-ink">내 포인트</p>
            <p className={`text-[28px] font-extrabold leading-tight tabular-nums ${shop.point_balance < 0 ? "text-sun-ink" : "text-olive-ink"}`}>{shop.point_balance}P</p>
          </div>
          <Link to="/points" className="tap flex grow items-center justify-center whitespace-nowrap rounded-full bg-white px-3 text-[15px] font-bold text-olive-ink shadow-card hover:bg-leaf-soft">
            포인트 내역
          </Link>
        </section>
        <p className="mt-4 break-keep text-base text-ink-sub">하루 약을 다 먹어 꽃이 피면 5P가 쌓여요. 포인트는 꽃 상점에서만 써요.</p>

        {error ? (
          <div className="fixed inset-x-4 top-16 z-20 mx-auto max-w-md rounded-2xl bg-white p-4 shadow-md lg:static lg:mt-4 lg:max-w-none lg:shadow-card">
            <div role="status" className="break-keep">
              <p className="font-bold text-olive-ink">{notice?.message ?? picked}</p>
              <p className="mt-1 text-ink-sub">상품 목록을 갱신하지 못했어요.</p>
            </div>
            <button type="button" disabled={loading} onClick={refresh}
              className="tap mt-3 w-full rounded-full bg-olive font-bold text-white disabled:opacity-70">
              {loading ? "불러오는 중…" : "목록 다시 불러오기"}
            </button>
          </div>
        ) : notice && (
          <div className="fixed inset-x-4 bottom-[calc(var(--tabs-height,0px)+1rem)] z-20 mx-auto flex max-w-md items-center gap-3 rounded-2xl bg-white py-3 pl-4 pr-1 shadow-lg ring-1 ring-inset ring-line lg:static lg:mt-4 lg:max-w-none lg:px-4 lg:shadow-card lg:ring-0">
            {notice.purchased && (
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-olive-soft text-olive lg:hidden">
                <svg aria-hidden="true" className="size-5" viewBox="0 0 24 24" fill="none">
                  <path d="M4 12.5 9.5 18 20 6" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            )}
            <p role="status" className="flex-1 break-keep text-base wrap-anywhere">
              <span className="font-bold text-ink lg:font-normal">{notice.message}</span>
              {notice.hint && <span className="block text-ink-sub lg:inline lg:text-ink"> {notice.hint}</span>}
            </p>
            <button type="button" aria-label="안내 닫기" onClick={() => setNotice(null)}
              className="tap size-12 shrink-0 rounded-full text-2xl text-ink-sub lg:hidden">×</button>
          </div>
        )}

        {seasonal.length > 0 && <ul className="mt-4 grid">{seasonal.map(renderItem)}</ul>}
      </div>
      <ul className="mt-4 grid grid-cols-2 gap-4 pb-6 lg:mt-0 xl:grid-cols-3">
        {regular.map(renderItem)}
      </ul>

      {detail && (
        <dialog
          ref={dialog}
          aria-labelledby="plant-title"
          aria-describedby="plant-description"
          className="fixed inset-0 m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-sm overflow-hidden rounded-[32px] bg-white text-center text-ink shadow-xl backdrop:bg-black/30 backdrop:backdrop-blur-md"
          onCancel={(event) => {
            event.preventDefault();
            if (!sending) setDetailCode(null);
          }}
          onClick={(event) => {
            if (event.target === event.currentTarget && !sending) setDetailCode(null);
          }}
        >
          <div className="relative flex max-h-[90dvh] flex-col px-5 pb-5 pt-8 [@media(max-height:480px)]:py-3">
            <button type="button" aria-label="닫기" disabled={sending} onClick={() => setDetailCode(null)}
              className="tap absolute right-2 top-2 z-10 rounded-full bg-cream text-2xl text-ink-sub hover:bg-surface-muted">×</button>
            <div className="shrink-0">
              <ShopFlower item={detail} className={`mx-auto max-w-full ${showStreak ? "size-[clamp(64px,90dvh-29rem,180px)]" : "size-[min(180px,28dvh)]"}`} />
            </div>
            <div className="overflow-y-auto overscroll-contain">
              <h2 id="plant-title" className="mt-2 text-2xl font-extrabold text-olive-ink">{detail.name}</h2>
              <p id="plant-description" className="mt-2 break-keep text-base text-ink-sub">{descriptions[detail.code]}</p>
              {showStreak && (
                <p className="mt-4 break-keep rounded-2xl bg-whitegold-light px-3 py-3 text-base text-sun-ink">
                  연속 {detail.code === "orchid" ? 5 : 10}일을 한 번만 달성하면<br />
                  이후 기록이 끊겨도 언제든 포인트로 구매할 수 있어요.
                </p>
              )}
              {!detail.owned && (
                <p className={`mt-4 text-base font-bold tabular-nums ${!reason && pointsShort > 0 ? "text-sun-ink" : "text-olive-ink"}`}>
                  {reason ? <Price item={detail} /> : pointsShort > 0
                    ? `${pointsShort}P 부족해요`
                    : `잠금 해제 후 남는 포인트 ${shop.point_balance - (detail.price_points ?? 0)}P`}
                </p>
              )}
            </div>
            <button
              type="button"
              disabled={sending || (detail.owned ? !canPick : !detail.purchasable)}
              onClick={() => {
                if (detail.flower_type_id === null) return;
                if (detail.owned && canPick) void pick(detail);
                else if (!detail.owned) void buy(detail);
              }}
              className={`tap mt-5 flex min-h-14 w-full shrink-0 items-center justify-center gap-2 rounded-full px-3 text-lg font-bold text-white disabled:opacity-100 ${detail.code === "poinsettia" ? "bg-[#973e36]" : "bg-olive"} ${detail.owned ? "disabled:bg-olive-soft disabled:text-olive-ink" : "disabled:bg-olive-muted disabled:text-ink-sub"}`}
            >
              {sending ? "처리 중…" : detail.owned ? ownedLabel(detail, isNext(detail))
                : reason ? <><LockIcon />{reason}</>
                : <>잠금 해제 <Price item={detail} /></>}
            </button>
          </div>
        </dialog>
      )}
    </div>
  );
}
