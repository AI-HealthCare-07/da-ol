import type { ReactNode } from "react";

// 접기·펼치기 (약 상세 C-2의 약 정보와 같은 모양). 생활습관 '근거 보기', 긴 공공데이터 원문(실패 화면, 검증 대체 문장)에서 씁니다.

export const FOLD_OVER = 100; // 공공데이터 원문은 수백 자라 이보다 길면 접어 둡니다

interface Props {
  summary: string;
  drugName: string;
  topic?: string;
  children: ReactNode;
  inList?: boolean;
}

export default function Fold({ summary, drugName, topic, children, inList = false }: Props) {
  return (
    <details className={`group scroll-mt-20 ${inList ? "" : "mt-2 border-t border-line"}`}>
      <summary
        className={`tap flex cursor-pointer items-center justify-between gap-2 text-olive-ink group-open:sticky group-open:top-14 group-open:z-[1] group-open:bg-white ${inList ? "-my-2.5" : ""}`}
        onClick={(event) => {
          const row = event.currentTarget;
          const details = row.closest("details");
          // 고정된 제목에서 접을 때만 본래 항목으로 돌아간다.
          if (details?.open && details.getBoundingClientRect().top < row.getBoundingClientRect().top) {
            details.scrollIntoView({ block: "start", behavior: "instant" });
          }
        }}
      >
        <span className="min-w-0 text-base font-bold">
          <span className="group-open:hidden">
            <span className="sr-only">{drugName} {topic} </span>{summary}
          </span>
          <span className="hidden items-center gap-1 group-open:flex">
            <span className="truncate">{drugName}</span>
            <span className="shrink-0">· {topic ?? summary}</span>
          </span>
        </span>
        <span className="flex shrink-0 items-center gap-2 font-normal text-olive">
          <span className="hidden group-open:inline">접기</span>
          <svg aria-hidden="true" viewBox="0 0 16 16" className="size-5 transition-transform group-open:rotate-180 motion-reduce:transition-none">
            <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </span>
      </summary>
      <div className="mt-2 space-y-2 rounded-xl bg-cream p-4 leading-7 whitespace-pre-line">{children}</div>
    </details>
  );
}
