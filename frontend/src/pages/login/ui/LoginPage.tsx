import { useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { demoLogin } from "@/shared/api/auth";
import { ApiError } from "@/shared/api/client";
import { DEMO_ENABLED } from "@/shared/config/env";
import { goKakaoLogin } from "@/shared/lib/kakao";

const DEMO_UNAVAILABLE_MESSAGE = "지금은 둘러보기를 쓸 수 없어요";

// 둘러보기 실패 안내. 429(오늘 한도)·503(준비 안 됨)은 서버 문구, JSON이 아닌 응답·네트워크 오류는 기본 문구
function demoErrorMessage(e: unknown): string {
  if (e instanceof ApiError && (e.code === "RATE_LIMITED" || e.code === "DEMO_UNAVAILABLE")) return e.message;
  return DEMO_UNAVAILABLE_MESSAGE;
}

// A-1-1 로그인. 카카오 + (2차 USER-014, 켜 둔 경우만) 로그인 없이 둘러보기
export default function LoginPage() {
  const loc = useLocation();
  const navigate = useNavigate();
  const { signIn, guestNotice } = useAuth();
  const [demoError, setDemoError] = useState("");
  const [starting, setStarting] = useState(false);
  const error = demoError || (loc.state as { error?: string } | null)?.error || guestNotice;
  // 카카오톡 알림의 [다올 열기](/partner)로 왔다가 로그인하면 파트너 화면으로 돌아감 (REQ-NOTI-006)
  const from = (loc.state as { from?: string } | null)?.from;
  const returnTo = from?.startsWith("/partner") ? from : undefined;

  const startDemo = async () => {
    setStarting(true);
    setDemoError("");
    try {
      const res = await demoLogin();
      await signIn(res.access_token);
      void navigate("/", { replace: true });
    } catch (e) {
      setDemoError(demoErrorMessage(e));
      setStarting(false);
    }
  };

  return (
    <div className="mx-auto flex min-h-screen max-w-[480px] flex-col px-4 py-6">
      <div className="flex flex-1 flex-col justify-center text-center">
        <h1 className="text-3xl font-bold text-leaf">다올</h1>
        <p className="mt-2 text-ink-sub">처방전 한 장으로 복약 안내와 생활 습관 가이드를</p>
      </div>
      <div>
        {error && (
          <p role="alert" className="mb-2 rounded-xl bg-white p-4 text-center text-[15px] text-ink">
            {error}
          </p>
        )}
        <button
          className="tap w-full rounded-2xl bg-[#FEE500] py-4 text-lg font-bold text-[#191919]"
          onClick={() => goKakaoLogin({ returnTo })}
        >
          카카오로 시작하기
        </button>
        {DEMO_ENABLED && (
          <button
            type="button"
            className="tap mt-2 w-full py-2 text-[17px] text-ink-sub underline underline-offset-4 disabled:opacity-50"
            onClick={startDemo}
            disabled={starting}
          >
            {starting ? "둘러보기를 준비하는 중…" : "로그인 없이 둘러보기"}
          </button>
        )}
      </div>
    </div>
  );
}
