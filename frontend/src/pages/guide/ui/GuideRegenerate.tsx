import { useRef, useState } from "react";
import { ApiError } from "@/shared/api/client";

// D-2 [가이드 다시 만들기] (2차 REQ-GUIDE-005, 명세 7-2-1, 와이어프레임 D-2)
// 다 만든 복약 가이드에서만 보입니다. 확인 팝업 → 202면 7-1 폴링을 다시 시작해 진행 화면으로 바뀝니다.
// 429 RATE_LIMITED는 지금 가이드를 그대로 두고 안내만 표시합니다.

const LIMIT_MESSAGE = "오늘은 더 이상 다시 만들 수 없어요";

interface Props {
  sending: boolean;
  regenLeft: number;
  onRegenerate: () => Promise<void>;
}

export default function GuideRegenerate({ sending, regenLeft, onRegenerate }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [limited, setLimited] = useState(false);
  const [error, setError] = useState("");

  const regenerate = async () => {
    if (sending) return;
    dialog.current?.focus();
    setError("");
    try {
      await onRegenerate();
    } catch (e) {
      if (e instanceof ApiError && e.code === "RATE_LIMITED") setLimited(true);
      else setError(e instanceof ApiError ? e.message : "잠시 후 다시 시도해 주세요");
    } finally {
      dialog.current?.close();
    }
  };

  if (limited || regenLeft <= 0) {
    return (
      <p role="status" className="mt-6 rounded-3xl bg-white p-4 text-center text-ink-sub shadow-card">
        {LIMIT_MESSAGE}
      </p>
    );
  }

  return (
    <div className="mt-2">
      <button
        type="button"
        className="tap mx-auto flex items-center justify-center gap-2 rounded-lg px-3 text-base font-medium text-ink-sub hover:underline focus-visible:underline"
        disabled={sending}
        aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M20 10a8.5 8.5 0 1 0 0 5M20 4v6h-6" />
        </svg>
        가이드 다시 만들기
      </button>
      {error && (
        <p role="alert" className="mt-2 text-center text-error">
          {error}
        </p>
      )}
      <dialog
        ref={dialog}
        role="dialog"
        aria-label="가이드 다시 만들기"
        aria-modal="true"
        className="fixed inset-0 mx-auto mt-auto mb-0 max-h-dvh w-full max-w-[480px] overflow-y-auto rounded-t-3xl bg-white p-0 text-ink backdrop:bg-black/30 sm:my-auto sm:rounded-3xl"
        onCancel={(e) => {
          if (sending) e.preventDefault();
        }}
        onClick={(e) => {
          if (!sending && e.target === e.currentTarget) e.currentTarget.close();
        }}
        onKeyDown={(e) => {
          if (e.key !== "Tab") return;
          e.preventDefault();
          if (sending) return;
          // 두 버튼 사이에서 순환해 브라우저 주소창으로 초점이 빠지지 않게 한다.
          const [cancel, confirm] = e.currentTarget.querySelectorAll("button");
          (e.target === cancel ? confirm : cancel).focus();
        }}
      >
        <div className="px-4 py-6">
          <h2 className="text-xl font-bold">가이드를 새로 만들까요?</h2>
          <p className="mt-2 text-ink-sub">복약·생활습관 가이드를 모두 새로 만들어요</p>
          <p className="mt-2 text-ink-sub">오늘 {regenLeft}번 더 할 수 있어요</p>
          <div className="mt-6 grid grid-cols-2 gap-2">
            <button
              type="button"
              className="tap rounded-xl border-[1.5px] border-line bg-white text-lg font-bold"
              onClick={() => dialog.current?.close()}
              disabled={sending}
            >
              취소
            </button>
            <button
              type="button"
              className="tap rounded-xl bg-olive text-lg font-bold text-white"
              onClick={regenerate}
              disabled={sending}
            >
              {sending ? "요청하는 중..." : "만들기"}
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}
