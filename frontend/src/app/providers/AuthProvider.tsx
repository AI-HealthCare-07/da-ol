import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { refreshAccessToken, setAccessToken, setAuthHandlers } from "@/shared/api/client";
import { getMe, logout as logoutApi } from "@/shared/api/auth";
import type { Me } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";

type Status = "loading" | "guest" | "signed-in";

interface AuthValue {
  status: Status;
  me: Me | null;
  signIn: (accessToken: string) => Promise<Me>; // 카카오 로그인 성공 직후
  reloadMe: () => Promise<Me | null>;
  applyMe: (me: Me) => void; // 추가 정보 저장 응답처럼 이미 받은 내 정보로 갱신
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

const MOCK_ME: Me = {
  user_id: 0, nickname: "다올이", email: null, name: "김다올", birth_date: "1958-03-14",
  gender: "female", is_profile_completed: true, created_at: "2026-11-20T10:12:00+09:00",
};
// VITE_MOCK_NEW_USER=true면 처음 가입한 회원처럼 추가 정보 입력(A-1-2)부터 보여 줍니다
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

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>(USE_MOCK ? "signed-in" : "loading");
  const [me, setMe] = useState<Me | null>(USE_MOCK ? MOCK_START : null);

  const goGuest = useCallback(() => {
    setAccessToken(null);
    setMe(null);
    setStatus("guest");
  }, []);

  const reloadMe = useCallback(async () => {
    try {
      const m = await getMe();
      setMe(m);
      setStatus("signed-in");
      return m;
    } catch {
      goGuest();
      return null;
    }
  }, [goGuest]);

  // 앱 시작: 메모리에 토큰이 없으니 쿠키로 재발급 → 내 정보로 라우팅 결정
  useEffect(() => {
    if (USE_MOCK) return;
    setAuthHandlers({
      onSessionExpired: goGuest,
      onProfileRequired: () => setMe((m) => (m ? { ...m, is_profile_completed: false } : m)),
    });
    // 개발용 토큰이 있으면 재발급을 건너뜀. 두 경로 모두 promise 뒤에서 reloadMe를 불러 effect 안에서 바로 setState하지 않음
    if (DEV_TOKEN) setAccessToken(DEV_TOKEN);
    const ready = DEV_TOKEN ? Promise.resolve() : refreshAccessToken();
    ready.then(() => reloadMe()).catch(goGuest);
  }, [goGuest, reloadMe]);

  const signIn = useCallback(async (token: string) => {
    setAccessToken(token);
    const m = await getMe();
    setMe(m);
    setStatus("signed-in");
    return m;
  }, []);

  const signOut = useCallback(async () => {
    if (!USE_MOCK) {
      try {
        await logoutApi();
      } catch {
        /* 이미 로그아웃된 경우도 성공으로 봅니다 (명세 4장) */
      }
    }
    goGuest();
  }, [goGuest]);

  const applyMe = useCallback((m: Me) => {
    setMe(m);
    setStatus("signed-in");
  }, []);

  const value = useMemo(
    () => ({ status, me, signIn, reloadMe, applyMe, signOut }),
    [status, me, signIn, reloadMe, applyMe, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("AuthProvider 안에서만 쓸 수 있어요");
  return ctx;
}
