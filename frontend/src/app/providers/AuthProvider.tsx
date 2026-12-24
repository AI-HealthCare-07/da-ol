import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { isSessionExpired, refreshAccessToken, setAccessToken, setAuthHandlers } from "@/shared/api/client";
import { getMe, logout as logoutApi } from "@/shared/api/auth";
import type { Me } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";
import { setHeaderPoints } from "@/shared/lib/headerPoints";
import { goKakaoLogin, KAKAO_LOGIN_UNAVAILABLE } from "@/shared/lib/kakao";
import { removeDeviceSubscription } from "@/shared/lib/webPush";

type Status = "loading" | "guest" | "signed-in";

interface AuthValue {
  status: Status;
  me: Me | null;
  signIn: (accessToken: string) => Promise<Me>; // 카카오 로그인 성공 직후
  reloadMe: () => Promise<Me | null>;
  applyMe: (me: Me) => void; // 추가 정보 저장 응답처럼 이미 받은 내 정보로 갱신
  signOut: () => Promise<void>;
  startKakao: () => Promise<void>; // 데모 회원 [카카오로 시작하기]: 로그아웃한 뒤 카카오 로그인 (USER-014)
  guestNotice: string | null; // 로그인 화면에 띄울 안내 (데모 회원이 24시간 뒤 지워짐)
}

const AuthContext = createContext<AuthValue | null>(null);

const MOCK_ME: Me = {
  profile_image_url: null,
  user_id: 0, nickname: "다올이", email: null, name: "김다올", birth_date: "1958-03-14",
  gender: "female", is_profile_completed: true, is_demo: import.meta.env.VITE_MOCK_DEMO === "true", is_partner: false,
  created_at: "2026-11-20T10:12:00+09:00",
};
// VITE_MOCK_NEW_USER=true면 처음 가입한 회원처럼 추가 정보 입력(A-1-2)부터 보여 줍니다
// VITE_MOCK_DEMO=true면 데모 회원(REQ-USER-014)처럼 상단 띠·막힘 안내를 보여 줍니다
const MOCK_START: Me =
  import.meta.env.VITE_MOCK_NEW_USER === "true"
    ? { ...MOCK_ME, name: null, birth_date: null, gender: null, is_profile_completed: false }
    : MOCK_ME;

// 개발 모드 전용: ?dev_token=... 으로 카카오 없이 로그인 (scripts/issue_dev_token.py로 발급, 30분 유효).
// - import.meta.env.DEV는 npm run dev에서만 true라 배포 빌드에서는 빠집니다.
// - 컴포넌트 밖에서 한 번만 읽습니다. 개발 모드의 StrictMode는 useEffect를 두 번 실행하는데,
//   안에서 읽고 주소에서 지우면 두 번째 실행이 토큰 없이 재발급을 시도해 로그아웃돼 버립니다.
function takeDevToken(): string | null {
  if (!import.meta.env.DEV) return null;
  const url = new URL(window.location.href);
  const token = url.searchParams.get("dev_token");
  if (token) {
    url.searchParams.delete("dev_token"); // 주소창·기록에 토큰을 남기지 않음
    window.history.replaceState(null, "", url);
  }
  return token;
}
const DEV_TOKEN = takeDevToken();

// 데모 회원으로 들어왔는지 표시만 남깁니다(토큰 아님). 24시간 뒤 회원이 지워져 재발급이 실패하면
// 앱을 다시 켰을 때도 '둘러보기 시간이 끝났어요'를 보여 주려고 씁니다 (USER-014, 와이어프레임 A-1-1)
const DEMO_FLAG_KEY = "daol_demo";
const DEMO_ENDED_MESSAGE = "둘러보기 시간이 끝났어요";
function rememberDemo(isDemo: boolean) {
  try {
    if (isDemo) localStorage.setItem(DEMO_FLAG_KEY, "1");
    else localStorage.removeItem(DEMO_FLAG_KEY);
  } catch {
    /* 저장소를 못 쓰면 안내만 빠집니다 */
  }
}
function wasDemo(): boolean {
  try {
    return localStorage.getItem(DEMO_FLAG_KEY) !== null;
  } catch {
    return false;
  }
}

// 종료 확인 전에는 새로고침해도 회원 화면을 복원하지 않습니다. 토큰은 저장하지 않습니다.
const LOGOUT_KEY = "daol_logout_pending";
function logoutPending(update?: boolean) {
  for (const key of ["localStorage", "sessionStorage"] as const) {
    try {
      const storage = window[key];
      if (update === true) storage.setItem(LOGOUT_KEY, "1");
      if (update === false) storage.removeItem(LOGOUT_KEY);
      if (storage.getItem(LOGOUT_KEY)) return true;
    } catch {
      // 저장소 접근이 제한된 환경에서는 메모리 상태로 보호합니다.
    }
  }
  return false;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState(() => !USE_MOCK && logoutPending());
  const [retrying, setRetrying] = useState(false);
  const [status, setStatus] = useState<Status>(USE_MOCK ? "signed-in" : "loading");
  const [me, setMe] = useState<Me | null>(USE_MOCK ? MOCK_START : null);
  const [guestNotice, setGuestNotice] = useState<string | null>(null);

  const goGuest = useCallback(() => {
    setAccessToken(null);
    setHeaderPoints(null); // 같은 탭에서 다른 계정으로 로그인할 때 앞 계정 포인트가 잠깐 보이지 않게 (REQ-MED-022)
    setMe(null);
    setStatus("guest");
  }, []);

  const expireSession = useCallback(() => {
    if (wasDemo()) {
      rememberDemo(false);
      setGuestNotice(DEMO_ENDED_MESSAGE);
    }
    goGuest();
  }, [goGuest]);

  const restoreFailed = useCallback((error: unknown) => {
    if (isSessionExpired(error)) return expireSession();
    // 일시적인 오류라면 다음 복원 때 확인할 수 있도록 데모 표시를 남깁니다.
    if (wasDemo()) setGuestNotice("둘러보기 상태를 확인하지 못했어요. 잠시 후 새로고침해 주세요.");
    goGuest();
  }, [expireSession, goGuest]);

  const reloadMe = useCallback(async () => {
    try {
      const m = await getMe();
      rememberDemo(m.is_demo);
      setMe(m);
      setStatus("signed-in");
      return m;
    } catch (error) {
      restoreFailed(error);
      return null;
    }
  }, [restoreFailed]);

  // 앱 시작: 메모리에 토큰이 없으니 쿠키로 재발급 → 내 정보로 라우팅 결정
  useEffect(() => {
    if (USE_MOCK) return;
    setAuthHandlers({
      onSessionExpired: expireSession,
      onProfileRequired: () => setMe((m) => (m ? { ...m, is_profile_completed: false } : m)),
    });
    if (logoutPending()) return;
    // 개발용 토큰이 있으면 재발급을 건너뜀. 두 경로 모두 promise 뒤에서 reloadMe를 불러 effect 안에서 바로 setState하지 않음
    if (DEV_TOKEN) setAccessToken(DEV_TOKEN);
    const ready = DEV_TOKEN ? Promise.resolve() : refreshAccessToken();
    // StrictMode에서 같은 재발급 요청을 기다리던 이전 effect는 복원 결과를 반영하지 않습니다.
    let active = true;
    ready.then(
      () => { if (active) void reloadMe(); },
      (error) => { if (active) restoreFailed(error); },
    );
    return () => { active = false; };
  }, [expireSession, reloadMe, restoreFailed]);

  const signIn = useCallback(async (token: string) => {
    setAccessToken(token);
    const m = await getMe();
    rememberDemo(m.is_demo);
    setGuestNotice(null);
    setMe(m);
    setStatus("signed-in");
    return m;
  }, []);

  const endSession = useCallback(async (retry = false) => {
    if (!USE_MOCK) logoutPending(true);
    rememberDemo(false);
    let confirmed = true;
    try {
      if (retry) await refreshAccessToken();
      await removeDeviceSubscription().catch(() => undefined);
      if (!USE_MOCK) await logoutApi();
    } catch (error) {
      confirmed = isSessionExpired(error);
    }
    goGuest();
    if (confirmed) logoutPending(false);
    setPending(!confirmed);
    return confirmed;
  }, [goGuest]);

  const signOut = useCallback(async () => { await endSession(); }, [endSession]);

  const startKakao = useCallback(async () => {
    if (!(await endSession())) return;
    if (!goKakaoLogin()) setGuestNotice(KAKAO_LOGIN_UNAVAILABLE);
  }, [endSession]);

  const applyMe = useCallback((m: Me) => {
    setMe(m);
    setStatus("signed-in");
  }, []);

  const value = useMemo(
    () => ({ status, me, signIn, reloadMe, applyMe, signOut, startKakao, guestNotice }),
    [status, me, signIn, reloadMe, applyMe, signOut, startKakao, guestNotice],
  );
  if (pending) {
    return (
      <main className="mx-auto max-w-[480px] p-6">
        <h1 className="text-xl font-bold" role="alert">로그아웃을 확인하지 못했어요</h1>
        <p className="my-4 text-ink-sub">회원 정보는 가려 두었어요. 인터넷 연결을 확인하고 다시 시도해 주세요.</p>
        <button className="tap w-full rounded-xl bg-olive font-bold text-white" disabled={retrying}
          onClick={async () => {
            setRetrying(true);
            await endSession(true);
            setRetrying(false);
          }}>
          {retrying ? "확인 중…" : "로그아웃 다시 시도"}
        </button>
      </main>
    );
  }
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("AuthProvider 안에서만 쓸 수 있어요");
  return ctx;
}
