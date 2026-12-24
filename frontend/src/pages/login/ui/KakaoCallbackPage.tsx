import { loginReturn } from "@/shared/lib/loginReturn";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { kakaoLogin } from "@/shared/api/auth";
import { ApiError } from "@/shared/api/client";
import { saveKakaoConsent } from "@/shared/api/partner";
import type { Me } from "@/shared/api/types";
import { useAuth } from "@/app/providers/AuthProvider";
import { takeKakaoState, type KakaoReturn } from "@/shared/lib/kakao";

// 카카오가 돌려보낸 code로 로그인하거나, 파트너 알림용 추가 동의를 저장합니다(REQ-NOTI-006, 명세 7-G POST /kakao-consents).
// 인가 코드는 한 번만 쓸 수 있어서, 개발 모드(StrictMode)에서 두 번 불리지 않게 막습니다.
const usedCodes = new Set<string>();
// state는 한 번 꺼내면 지워지는데 StrictMode는 초기값 함수도 두 번 부르므로, 꺼낸 결과를 state 값별로 기억해 둡니다
const takenStates = new Map<string, KakaoReturn | null>();
function takeOnce(state: string | null): KakaoReturn | null {
  const key = state ?? "";
  if (!takenStates.has(key)) takenStates.set(key, takeKakaoState(state));
  return takenStates.get(key) ?? null;
}

const LOGIN_FAILED = "카카오 로그인에 실패했어요. 다시 시도해 주세요";
const CONSENT_FAILED = "카카오 동의를 저장하지 못했어요. 다시 시도해 주세요";

// 로그인 뒤 갈 곳: 돌아갈 화면이 있으면 그곳, 아니면 홈. 추가 정보 입력 전이면 파트너는 파트너 화면, 아니면 A-1-2
function afterLogin(me: Me, returnTo?: string): string {
  const target = loginReturn(returnTo);
  if (target) return target;
  if (me.is_profile_completed) return "/";
  return me.is_partner ? "/partner" : "/signup/profile";
}

export default function KakaoCallbackPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { status, signIn } = useAuth();
  const [saved] = useState(() => takeOnce(params.get("state")));
  const started = useRef(false);
  const isConsent = saved?.purpose === "consent";
  const [showProgress, setShowProgress] = useState(false);

  // 보조기기가 빈 상태 영역을 먼저 인식한 뒤 진행 문구를 읽도록 합니다.
  useEffect(() => {
    const frame = requestAnimationFrame(() => setShowProgress(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (started.current) return;
    // 이전 세션 복원 결과가 새 로그인을 덮어쓰지 않도록 로그인과 추가 동의 모두 복원 후 처리합니다.
    if (status === "loading") return;
    started.current = true;

    const back = saved?.returnTo ?? "/my/notifications";
    const fail = (error: string) => {
      if (isConsent && status === "signed-in") void navigate(back, { replace: true, state: { partnerError: error } });
      else {
        const from = saved?.purpose === "login" ? saved.returnTo : undefined;
        void navigate("/login", { replace: true, state: { error, from } });
      }
    };
    if (params.get("error") === "access_denied") return fail(isConsent ? "카카오 동의가 취소되었어요" : "카카오 로그인이 취소되었어요");
    const code = params.get("code");
    if (!code || saved === null) return fail(isConsent ? CONSENT_FAILED : LOGIN_FAILED);
    if (usedCodes.has(code)) return; // 이미 처리 중인 code(StrictMode 두 번째 실행)
    usedCodes.add(code);

    if (isConsent) {
      if (status !== "signed-in") return fail("로그인이 필요해요");
      saveKakaoConsent(code)
        .then(() => navigate(back, { replace: true, state: { partnerAfter: saved.after ?? "consented" } }))
        .catch((e: unknown) => fail(e instanceof ApiError ? e.message : CONSENT_FAILED));
      return;
    }

    kakaoLogin(code)
      .then(async (res) => {
        const me = await signIn(res.access_token);
        void navigate(afterLogin(me, saved.returnTo), { replace: true });
      })
      .catch((e: unknown) => fail(e instanceof ApiError ? e.message : LOGIN_FAILED));
  }, [isConsent, navigate, params, saved, signIn, status]);

  return (
    <div role="status" className="flex min-h-screen items-center justify-center text-ink-sub">
      {showProgress && (isConsent ? "카카오 동의를 저장하는 중…" : "로그인하는 중…")}
    </div>
  );
}
