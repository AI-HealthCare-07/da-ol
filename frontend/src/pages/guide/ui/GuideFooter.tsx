import type { DatedSource } from "../api/guide";

// D-2 하단: 근거 문서 출처·기준일 + 의료 면책 문구 (명세 7-1 비고, GUIDE-003·006)

export default function GuideFooter({ sources, disclaimer }: { sources: DatedSource[]; disclaimer: string | null }) {
  if (sources.length === 0 && !disclaimer) return null;
  return (
    <footer className="mt-6 space-y-4 border-t border-line pt-4 leading-7 text-ink-sub">
      {sources.length > 0 && (
        <ul className="space-y-2">
          {sources.map((s) => (
            <li key={s.name}>
              출처: {s.name} · {s.data_fetched_at} 기준
            </li>
          ))}
        </ul>
      )}
      {disclaimer && <p className="rounded-2xl bg-surface-muted p-4 break-keep text-ink">{disclaimer}</p>}
    </footer>
  );
}
