import { useEffect, useState } from "react";
import { ApiError } from "@/shared/api/client";
import { searchDrugs, type DrugSearchItem } from "@/shared/api/prescriptions";

// B-1-3 약 검색 (명세 6장 GET /drugs). 2자 이상, 300ms 디바운스, 최대 10개.
// 결과가 없으면 [이름 그대로 저장] → drug_id null, '안내 정보 없음' 약으로 저장(REQ-OCR-005).

export interface PickedDrug {
  drug_id: number | null;
  drug_name: string;
  ingredient_name: string | null;
}

export default function DrugSearch({ onPick }: { onPick: (drug: PickedDrug) => void }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<DrugSearchItem[] | null>(null); // null = 아직 검색 전
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const query = q.trim();
  const tooShort = query.replace(/\s/g, "").length < 2;

  useEffect(() => {
    if (tooShort) {
      setItems(null);
      setError("");
      return;
    }
    const ctrl = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const res = await searchDrugs(query.slice(0, 50), ctrl.signal);
        setItems(res.items);
        setError("");
      } catch (e) {
        if (ctrl.signal.aborted) return;
        setItems(null);
        setError(e instanceof ApiError ? e.message : "검색하지 못했어요. 다시 시도해 주세요");
      } finally {
        if (!ctrl.signal.aborted) setLoading(false);
      }
    }, 300);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [query, tooShort]);

  return (
    <div>
      <input
        className="tap w-full rounded-xl border-[1.5px] border-line bg-white px-4 text-lg outline-none focus:border-leaf"
        value={q}
        maxLength={50}
        onChange={(e) => setQ(e.target.value)}
        placeholder="약 이름을 2자 이상 입력해 주세요"
        aria-label="약 이름 검색"
        autoFocus
      />
      {loading && <p className="mt-2 text-[15px] text-ink-sub">찾는 중…</p>}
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
                <span className="block font-bold">{d.item_name}</span>
                <span className="block text-[14px] text-ink-sub">
                  {[d.ingredient_name, d.company].filter(Boolean).join(" · ")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {items && items.length === 0 && !loading && (
        <div className="mt-2 rounded-xl bg-white p-4">
          <p className="text-ink-sub">검색 결과가 없어요. 약 이름 그대로 저장할 수도 있어요.</p>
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
