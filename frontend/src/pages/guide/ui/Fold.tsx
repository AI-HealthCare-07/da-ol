import type { ReactNode } from "react";

// 접기·펼치기 (약 상세 C-2의 약 정보와 같은 모양). 생활습관 '근거 보기', 긴 공공데이터 원문(실패 화면, 검증 대체 문장)에서 씁니다.

export const FOLD_OVER = 100; // 공공데이터 원문은 수백 자라 이보다 길면 접어 둡니다

/** inList: 목록 항목 안에서 쓸 때는 위 구분선을 빼고, 누르는 높이 48px 중 글줄(28px)보다 큰 만큼을 위아래 10px씩 당겨 앞의 • 와 높이를 맞춥니다 */
export default function Fold({ summary, children, inList = false }: { summary: ReactNode; children: ReactNode; inList?: boolean }) {
  return (
    <details className={`group ${inList ? "" : "mt-2 border-t border-line pt-2"}`}>
      <summary className={`tap flex cursor-pointer items-center justify-between ${inList ? "-my-2.5" : ""}`}>
        {summary}
        <span className="flex items-center gap-2 text-[14px] font-normal text-ink-sub">
          <span className="hidden group-open:inline">접기</span>
          <span aria-hidden className="text-base transition-transform group-open:rotate-180">▾</span>
        </span>
      </summary>
      <div className="mt-2 whitespace-pre-line text-[15px] leading-7 text-ink-sub">{children}</div>
    </details>
  );
}
