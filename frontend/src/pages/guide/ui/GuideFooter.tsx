import type { DatedSource } from "../api/guide";

// D-2 하단 고정: 근거 문서 출처·기준일 + 의료 면책 문구 (명세 7-1 비고, GUIDE-003·006)

export default function GuideFooter({ sources, disclaimer }: { sources: DatedSource[]; disclaimer: string | null }) {
  if (sources.length === 0 && !disclaimer) return null;
  return (
    <footer>
      {sources.length > 0 && (
        <ul>
          {sources.map((s) => (
            <li key={s.name}>
              {s.name} · 기준일 {s.data_fetched_at}
            </li>
          ))}
        </ul>
      )}
      {disclaimer && <p>{disclaimer}</p>}
    </footer>
  );
}
