// E-1 회원탈퇴 + 확인 팝업 (REQ-USER-011, 명세 7-F DELETE /users/me). 데모 회원은 탈퇴 대신 24시간 자동 삭제 안내 (REQ-USER-014)
import { useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import type { Me } from "@/shared/api/types";
import { withdrawMe } from "../api/profile";

interface Props {
  profile: Me;
  onSignOut: () => Promise<void>;
  onStartKakao: () => void;
}

export default function WithdrawSection({ profile, onSignOut, onStartKakao }: Props) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const confirm = useRef<HTMLButtonElement>(null);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");

  useLayoutEffect(() => {
    if (error) cancel.current?.focus();
  }, [error]);

  const handleWithdraw = async () => {
    setWithdrawing(true);
    setError("");
    try {
      await withdrawMe();
      await onSignOut();
      void navigate("/login", {
        replace: true,
        state: { error: "회원탈퇴가 완료되었어요. 30일 후 모든 기록이 삭제돼요." },
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "탈퇴를 처리하지 못했어요. 잠시 후 다시 시도해 주세요");
      setWithdrawing(false);
    }
  };

  if (profile.is_demo) {
    return (
      <section className="mt-6" aria-label="계정 안내">
        <DemoKakaoNotice
          message="둘러보기 계정은 24시간 뒤에 자동으로 사라져요"
          onStart={onStartKakao}
        />
      </section>
    );
  }

  return (
    <section className="mt-2" aria-label="계정 관리">
      <button
        type="button"
        onClick={() => {
          setError("");
          dialog.current?.showModal();
        }}
        className="tap mx-auto block px-4 text-base text-ink-sub underline underline-offset-4"
      >
        회원탈퇴
      </button>

      <dialog
        ref={dialog}
        role="dialog"
        aria-labelledby="withdraw-dialog-title"
        aria-describedby="withdraw-dialog-description"
        className="fixed inset-0 m-auto max-h-[calc(100dvh-1rem)] w-[calc(100%-2rem)] max-w-[400px] overflow-y-auto overscroll-contain rounded-3xl bg-white text-ink shadow-card backdrop:bg-ink/40"
        onCancel={(e) => { if (withdrawing) e.preventDefault(); }}
        onKeyDown={(e) => {
          if (e.key !== "Tab") return;
          e.preventDefault();
          if (withdrawing) return;
          const next = e.target === cancel.current ? confirm : cancel;
          next.current?.focus();
        }}
      >
        <div className="p-6 [@media(max-height:360px)]:px-4 [@media(max-height:360px)]:py-3">
          <h2 id="withdraw-dialog-title" className="text-xl font-extrabold">
            정말 탈퇴할까요?
          </h2>
          <p id="withdraw-dialog-description" className="mt-2 [@media(max-height:360px)]:mt-1 text-base leading-7 text-pretty break-keep text-ink-sub">
            탈퇴하면 30일 후 모든 기록이 삭제되고, 그동안 다시 가입할 수 없어요
          </p>
          {error && (
            <p role="alert" className="mt-4 rounded-xl bg-error-soft px-4 py-3 text-base text-balance break-keep text-error [@media(max-height:360px)]:mt-2 [@media(max-height:360px)]:py-2">
              {error}
            </p>
          )}
          <div className="mt-6 flex gap-2 [@media(max-height:360px)]:mt-3">
            <button
              ref={cancel}
              type="button"
              onClick={() => dialog.current?.close()}
              disabled={withdrawing}
              className="tap flex-1 rounded-2xl bg-surface-muted text-base font-bold text-ink"
            >
              취소
            </button>
            <button
              ref={confirm}
              type="button"
              onClick={() => void handleWithdraw()}
              disabled={withdrawing}
              className="tap flex-1 rounded-2xl bg-error text-base font-bold text-white"
            >
              {withdrawing ? "처리 중…" : "탈퇴하기"}
            </button>
          </div>
        </div>
      </dialog>
    </section>
  );
}
