import type { InProgress } from "../api/guide";

// D-2 진행 상태: 가이드 만드는 중 → 내용 확인 중. 검증이 끝나기 전에는 본문을 보여 주지 않아요 (명세 7-1 비고)

const STEP_TEXT: Record<InProgress["status"], string> = {
  generating: "가이드를 만들고 있어요",
  verifying: "내용을 확인하고 있어요",
};

export default function GuideProgress({ status }: { status: InProgress["status"] }) {
  return <p aria-live="polite">{STEP_TEXT[status]}…</p>;
}
