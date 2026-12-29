import { loginReturn } from "@/shared/lib/loginReturn";
import { useState } from "react";
import { matchPath, useLocation, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { demoLogin } from "@/shared/api/auth";
import { ApiError } from "@/shared/api/client";
import { DEMO_ENABLED } from "@/shared/config/env";
import wavingFairy from "@/shared/assets/fairy-wave.webp";
import { goKakaoLogin, KAKAO_LOGIN_UNAVAILABLE } from "@/shared/lib/kakao";
import "./LoginPage.css";

const DEMO_UNAVAILABLE_MESSAGE = "지금은 둘러보기를 쓸 수 없어요";
const DEMO_LABEL = "로그인 없이 둘러보기";
const DEMO_PROGRESS = "둘러보기를 준비하는 중…";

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
  const [startError, setStartError] = useState("");
  const [starting, setStarting] = useState(false);
  const error = starting ? null : startError || (loc.state as { error?: string } | null)?.error || guestNotice;
  // 파트너 초대에서 다시 로그인할 때만 최초 요청과 같은 친구 목록 동의를 받습니다.
  const from = (loc.state as { from?: string } | null)?.from;
  const withFriends = !!from && !!matchPath("/partner/invite/:token", from);
  const returnTo = loginReturn(from);

  const startDemo = async () => {
    setStarting(true);
    setStartError("");
    try {
      const res = await demoLogin();
      await signIn(res.access_token);
      void navigate(returnTo?.startsWith("/?") ? returnTo : "/", { replace: true });
    } catch (e) {
      setStartError(demoErrorMessage(e));
      setStarting(false);
    }
  };

  return (
    <main className="login-page mx-auto flex min-h-dvh max-w-[480px] flex-col justify-center px-4 pt-6 pb-[max(24px,env(safe-area-inset-bottom))] sm:px-6">
      <div className="login-intro text-center">
        <h1 className="flex items-center justify-center gap-2 font-brand leading-none text-olive-ink">
          <img src="/icons/logo-mark.png" alt="" className="login-mark" />
          <span className="translate-y-2">다올</span>
        </h1>
        <p className="mx-auto mt-4 max-w-[22rem] text-lg leading-7 font-medium text-balance break-keep text-ink-sub max-[359px]:text-base">
          처방전 한 장으로 복약 안내와 생활 습관 가이드를 받아보세요
        </p>
        <div aria-hidden="true" className="login-illustration relative mx-auto aspect-square overflow-hidden rounded-full bg-leaf-soft">
          <svg viewBox="0 0 260 260" className="absolute inset-0 size-full">
            <circle cx="195" cy="60" r="22" className="fill-whitegold" />
            <path d="M0 172Q60 139 153 182T260 177V260H0Z" className="fill-olive-soft" />
            <path d="M0 219Q82 206 155 175T260 163V260H0Z" className="fill-olive-line" />
            <path d="M52 81q0 12 11 12-11 0-11 12 0-12-11-12 11 0 11-12M214 120q0 9 8 9-8 0-8 9 0-9-8-9 8 0 8-9" className="fill-sun" />
            <ellipse cx="130" cy="211" rx="53" ry="8" className="fill-olive/15" />
          </svg>
          <img src={wavingFairy} alt="" className="absolute bottom-[17%] left-1/2 h-[68%] w-auto -translate-x-1/2" />
        </div>
      </div>
      <div className="login-actions">
        {error && (
          <p role="alert" className="mb-4 rounded-2xl bg-error-soft p-4 text-center leading-7 text-balance break-keep text-error [overflow-wrap:anywhere]">
            {error}
          </p>
        )}
        <div className="login-buttons">
          <button
            type="button"
            className="tap w-full rounded-2xl bg-[#FEE500] py-4 text-lg font-bold text-[#191919] disabled:opacity-50"
            onClick={() => {
              if (!goKakaoLogin({ returnTo, withFriends })) setStartError(KAKAO_LOGIN_UNAVAILABLE);
            }}
            disabled={starting}
          >
            카카오로 시작하기
          </button>
          {DEMO_ENABLED && (
            <>
              <button
                type="button"
                className="tap mt-2 w-full rounded-2xl py-2 text-lg font-bold text-olive-ink underline underline-offset-4 enabled:hover:bg-leaf-soft disabled:text-ink-sub disabled:no-underline"
                onClick={startDemo}
                disabled={starting}
                aria-label={DEMO_LABEL}
              >
                <span aria-hidden="true">{starting ? DEMO_PROGRESS : DEMO_LABEL}</span>
              </button>
              <span role="status" className="sr-only">{starting ? DEMO_PROGRESS : ""}</span>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
