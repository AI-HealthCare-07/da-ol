import type { GardenResponse } from "../api/garden";

// 화단 앨범 달 넘기기 (REQ-MED-020, A-3). 지난달 · 2026년 11월 · 다음달
// 넘길 달이 없으면(가입한 달·이번 달) 그 화살표를 끕니다. 고른 달은 화단 화면이 getGarden(month)로 다시 불러옵니다.
function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return `${y}년 ${m}월`;
}

interface Props {
  garden: Pick<GardenResponse, "month" | "prev_month" | "next_month">;
  changing: boolean;
  onChange: (month: string) => void;
}

export default function GardenMonthNav({ garden, changing, onChange }: Props) {
  const { month, prev_month, next_month } = garden;
  const button = "tap inline-flex items-center gap-2 text-base font-semibold text-olive disabled:text-ink-sub disabled:opacity-60";
  const arrow = (
    <svg aria-hidden="true" width="9" height="16" viewBox="0 0 9 16" fill="none">
      <path d="M1.5 2 7.5 8l-6 6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
  return (
    <nav aria-label="화단 달 넘기기" className="mx-4 flex items-center justify-between">
      <button
        type="button"
        className={button}
        disabled={changing || prev_month === null}
        onClick={() => prev_month && onChange(prev_month)}
        aria-label="지난달 화단"
      >
        <span className="rotate-180">{arrow}</span>지난달
      </button>
      <h2 aria-live="polite" aria-atomic="true" className="relative text-lg font-bold text-ink">
        {monthLabel(month)}
        {changing && (
          <>
            <span className="sr-only">, 다른 달 불러오는 중</span>
            <span
              aria-hidden="true"
              className="absolute top-1/2 left-full ml-2 size-4 -translate-y-1/2 rounded-full border-2 border-olive-line border-t-olive motion-safe:animate-spin"
            />
          </>
        )}
      </h2>
      <button
        type="button"
        className={button}
        disabled={changing || next_month === null}
        onClick={() => next_month && onChange(next_month)}
        aria-label="다음달 화단"
      >
        다음달{arrow}
      </button>
    </nav>
  );
}
