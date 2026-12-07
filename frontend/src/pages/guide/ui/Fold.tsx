import type { ReactNode } from "react";

// 접기·펼치기 (약 상세 C-2의 약 정보와 같은 모양). 생활습관 '근거 보기', 실패 화면의 긴 공공데이터 원문에서 씁니다.

export default function Fold({ summary, children }: { summary: ReactNode; children: ReactNode }) {
  return (
    <details className="group mt-2 border-t border-line pt-2">
      <summary className="tap flex cursor-pointer items-center justify-between">
        {summary}
        <span className="flex items-center gap-1 text-[14px] font-normal text-ink-sub">
          <span className="hidden group-open:inline">접기</span>
          <span aria-hidden className="text-base transition-transform group-open:rotate-180">▾</span>
        </span>
      </summary>
      <div className="mt-1 whitespace-pre-line text-[15px] leading-7 text-ink-sub">{children}</div>
    </details>
  );
}
