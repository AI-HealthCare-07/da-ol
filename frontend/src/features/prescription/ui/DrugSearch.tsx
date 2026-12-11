import { useEffect, useState } from "react";
import { ApiError } from "@/shared/api/client";
import { searchDrugs, type DrugSearchItem } from "@/shared/api/prescriptions";

// B-1-3 약 검색 (명세 6장 GET /drugs). 2자 이상, 300ms 디바운스, 최대 10개.
// [이름 그대로 저장]은 결과가 있어도 항상 둡니다 → drug_id null, '안내 정보 없음' 약으로 저장(REQ-OCR-005).
// 검색은 이름 유사도(pg_trgm)라 내 약이 DB에 없어도 비슷한 다른 약이 나올 수 있어서, 엉뚱한 약을 고르지 않게 하려는 것(#148 리뷰).

// 이름이 그대로 맞지 않는 결과에 붙이는 표시. 성분으로 찾은 약은 상품명이 검색어와 전혀 달라서 왜 나왔는지 알려 줍니다 (#220).
const MATCH_BADGE: Partial<Record<DrugSearchItem["matched_by"], { label: string; className: string }>> = {
  similar: { label: "이름이 비슷한 약", className: "bg-whitegold-light text-sun-ink" }, // 이름만 비슷해서 엉뚱한 약일 수 있음 -> 주의 색
  ingredient: { label: "성분으로 찾은 약", className: "border border-line bg-cream text-ink-sub" }, // 성분이 같은 약 -> 중립 색
};

// 공백을 뺀 2자부터 검색 (서버 검사와 같은 기준). 한 글자는 결과가 너무 많고 유사도도 의미가 없습니다.
const isTooShort = (query: string) => query.replace(/\s/g, "").length < 2;

export interface PickedDrug {
  drug_id: number | null;
  drug_name: string;
  ingredient_name: string | null;
}

export default function DrugSearch({ onPick }: { onPick: (drug: PickedDrug) => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<DrugSearchItem[] | null>(null); // null = 아직 검색 전
  const [isFetching, setIsFetching] = useState(false);
  const [error, setError] = useState("");

  const query = q.trim();
  const tooShort = isTooShort(query);
  // 짧아지는 순간 취소된 요청은 isFetching을 끄지 않으므로, 짧을 때는 '찾는 중'을 숨김
  const loading = !tooShort && isFetching;

  /** 입력: 검색어가 짧아지면 이전 결과·오류를 여기서 비움 (effect 안에서 비우면 렌더가 한 번 더 돎) */
  const changeQuery = (next: string) => {
    setQ(next);
    if (isTooShort(next.trim())) {
      setItems(null);
      setError("");
    }
  };

  useEffect(() => {
    if (tooShort) return;
    // 300ms 디바운스 (명세 6장). 글자를 칠 때마다 부르지 않고 입력이 멈추면 검색합니다.
    // AbortController: 새 글자를 치면 이전 요청을 취소합니다. 늦게 도착한 옛 결과가 새 결과를 덮어쓰지 않게 하려는 것입니다.
    const ctrl = new AbortController();
    const timer = setTimeout(async () => {
      setIsFetching(true);
      try {
        const res = await searchDrugs(query.slice(0, 50), ctrl.signal);
        setItems(res.items);
        setError("");
      } catch (e) {
        if (ctrl.signal.aborted) return; // 우리가 취소한 요청이라 에러로 보여 주지 않음
        setItems(null);
        setError(e instanceof ApiError ? e.message : "검색하지 못했어요. 다시 시도해 주세요");
      } finally {
        if (!ctrl.signal.aborted) setIsFetching(false);
      }
    }, 300);
    // 정리 함수: 다음 입력으로 이 effect가 다시 돌기 전에(또는 화면을 떠날 때) 예약·요청을 모두 취소
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [query, tooShort]);

  return (
    <div>
      {/* '찾는 중…'을 입력창 안에 겹쳐 띄움. 목록 위에 줄로 끼우면 글자마다 목록이 위아래로 흔들림 */}
      <div className="relative">
        <input
          className="tap w-full rounded-xl border-[1.5px] border-line bg-white pl-4 pr-20 text-lg outline-none focus:border-leaf"
          value={q}
          maxLength={50}
          onChange={(e) => changeQuery(e.target.value)}
          placeholder="약 이름·성분명 (2자 이상)"
          aria-label="약 이름·성분명 검색"
          autoFocus
        />
        {loading && (
          <span role="status" className="pointer-events-none absolute inset-y-0 right-4 flex items-center text-[15px] text-ink-sub">
            찾는 중…
          </span>
        )}
      </div>
      {error && <p className="mt-2 text-[15px] text-[#c0502a]">{error}</p>}

      {items && items.length > 0 && (
        <ul className="mt-2 divide-y divide-line overflow-hidden rounded-xl border border-line bg-white">
          {items.map((d) => (
            <li key={d.drug_id}>
              <button
                type="button"
                className="tap w-full px-4 py-2.5 text-left"
                onClick={() => onPick({ drug_id: d.drug_id, drug_name: d.item_name, ingredient_name: d.ingredient_name })}
              >
                <span className="block font-bold">
                  {d.item_name}
                  {MATCH_BADGE[d.matched_by] && (
                    <span
                      className={`ml-2 rounded-md px-1.5 py-0.5 align-middle text-[13px] font-normal ${MATCH_BADGE[d.matched_by]?.className}`}
                    >
                      {MATCH_BADGE[d.matched_by]?.label}
                    </span>
                  )}
                </span>
                <span className="block text-[14px] text-ink-sub">
                  {[d.ingredient_name, d.company].filter(Boolean).join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {items && items.length > 0 && (
        <button
          type="button"
          className="tap mt-2 w-full rounded-xl px-4 py-2 text-left text-[15px] text-ink-sub"
          onClick={() => onPick({ drug_id: null, drug_name: query, ingredient_name: null })}
        >
          찾는 약이 없나요? <span className="font-bold text-leaf underline">'{query}' 그대로 저장</span>
        </button>
      )}

      {items && items.length === 0 && (
        <div className="mt-2 rounded-xl bg-white p-4">
          <p className="text-ink-sub">검색 결과가 없어요. 약 이름 그대로 저장할 수도 있어요.</p>
          <p className="mt-1 text-[14px] text-ink-sub">먹는 약만 등록할 수 있어요. 연고·안약·주사는 검색되지 않아요.</p>
          <button
            type="button"
            className="tap mt-3 w-full rounded-xl border-[1.5px] border-leaf font-bold text-leaf"
            onClick={() => onPick({ drug_id: null, drug_name: query, ingredient_name: null })}
          >
            '{query}' 이름 그대로 저장
          </button>
        </div>
      )}
    </div>
  );
}
