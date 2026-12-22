// E-1 회원탈퇴 + 확인 팝업 (REQ-USER-011, 명세 7-F DELETE /users/me). 데모 회원은 탈퇴 대신 24시간 자동 삭제 안내 (REQ-USER-014)
import { useEffect, useState } from "react";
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
  const [confirming, setConfirming] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!confirming) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !withdrawing) setConfirming(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirming, withdrawing]);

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
    <section className="mt-6" aria-label="계정 관리">
      <button
        type="button"
        onClick={() => {
          setError("");
          setConfirming(true);
        }}
        className="tap w-full rounded-xl border-[1.5px] border-line bg-white px-4 text-base text-[#c0502a]"
      >
        회원탈퇴
      </button>

      {confirming && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-black/40 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="withdraw-dialog-title"
        >
          <div className="w-full max-w-[400px] rounded-2xl bg-white p-6 shadow-lg">
            <h2 id="withdraw-dialog-title" className="text-xl font-bold text-ink">
              정말 탈퇴할까요?
            </h2>
            <p className="mt-2 break-keep text-base text-ink-sub">
              탈퇴하면 30일 후 모든 기록이 삭제되고, 그동안 다시 가입할 수 없어요
            </p>
            {error && (
              <p role="alert" className="mt-4 rounded-xl bg-[#fbeee8] p-4 text-base text-[#c0502a]">
                {error}
              </p>
            )}
            <div className="mt-6 flex gap-2">
              <button
                type="button"
                onClick={() => setConfirming(false)}
                disabled={withdrawing}
                className="tap flex-1 rounded-xl border-[1.5px] border-line bg-white text-base font-bold text-ink"
              >
                취소
              </button>
              <button
                type="button"
                onClick={() => void handleWithdraw()}
                disabled={withdrawing}
                className="tap flex-1 rounded-xl bg-[#c0502a] text-base font-bold text-white"
              >
                {withdrawing ? "처리 중…" : "탈퇴하기"}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
