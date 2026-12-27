// 카카오 로그인·추가 동의: 카카오 인가 페이지로 보냈다가 redirect_uri(/auth/kakao/callback)로 code를 받아 옵니다.
// redirect_uri는 백엔드 KAKAO_REDIRECT_URI, 카카오 개발자 콘솔 등록 값과 똑같아야 합니다.
// 로그인과 파트너 알림용 추가 동의(REQ-NOTI-006)가 같은 콜백을 쓰므로, 무엇을 하려던 것인지 state와 함께 저장합니다.

const STATE_KEY = "daol_kakao_state";
export const KAKAO_LOGIN_UNAVAILABLE = "지금은 카카오로 로그인할 수 없어요. 잠시 후 다시 시도해 주세요.";

export type KakaoPurpose = "login" | "consent";

export interface KakaoReturn {
  purpose: KakaoPurpose;
  returnTo?: string; // 끝나고 돌아갈 화면 (예: 파트너 초대 화면)
  after?: "invite"; // 추가 동의 뒤 E-3에서 바로 초대 링크를 만듦
}

interface SavedState extends KakaoReturn {
  state: string;
}

function goAuthorize(saved: KakaoReturn, scope?: string) {
  const clientId = import.meta.env.VITE_KAKAO_CLIENT_ID;
  const redirectUri = import.meta.env.VITE_KAKAO_REDIRECT_URI;
  if (!clientId || !redirectUri) return false;
  const state = crypto.randomUUID();
  try {
    // 다른 사이트가 보낸 요청이 아닌지 확인용
    sessionStorage.setItem(STATE_KEY, JSON.stringify({ ...saved, state } satisfies SavedState));
  } catch {
    /* 저장 못 하는 환경이면 확인을 건너뜁니다 */
  }
  const params = new URLSearchParams({ client_id: clientId, redirect_uri: redirectUri, response_type: "code", state });
  if (scope) params.set("scope", scope);
  const url = new URL("https://kauth.kakao.com/oauth/authorize");
  url.search = params.toString();
  window.location.href = url.toString();
  return true;
}

// 카카오 로그인. 파트너 초대 화면은 친구 목록 제공 동의(`friends`, 카카오 '이용 중 동의' 항목)를 같이 받고 초대 화면으로 돌아옵니다.
// scope를 넣으면 그 항목만 묻기 때문에, 로그인에 쓰는 닉네임(profile_nickname)도 같이 넣습니다.
export function goKakaoLogin(opts: { withFriends?: boolean; returnTo?: string } = {}) {
  return goAuthorize(
    { purpose: "login", returnTo: opts.returnTo },
    opts.withFriends ? "profile_nickname,friends" : undefined,
  );
}

// 파트너 알림용 카카오 추가 동의(카카오톡 메시지 전송·친구 목록 제공, 명세 7-G POST /kakao-consents)
export function goKakaoConsent(returnTo: string, after?: "invite") {
  return goAuthorize({ purpose: "consent", returnTo, after }, "talk_message,friends");
}

// 시작 때 저장한 state와 카카오가 돌려준 state가 같으면 저장한 목적을 돌려주고, 아니면 null(로그인 CSRF 방지).
// 저장한 값이 없으면 우리 사이트에서 시작한 요청이 아니므로 실패로 봅니다. 저장소 자체를 못 쓰는 환경만 로그인으로 통과시킵니다.
export function takeKakaoState(state: string | null): KakaoReturn | null {
  let raw: string | null;
  try {
    raw = sessionStorage.getItem(STATE_KEY);
    sessionStorage.removeItem(STATE_KEY);
  } catch {
    return { purpose: "login" };
  }
  if (raw === null || state === null) return null;
  try {
    const saved = JSON.parse(raw) as SavedState;
    if (saved.state !== state) return null;
    // 돌아갈 곳은 우리 사이트 안의 경로만
    const returnTo = saved.returnTo?.startsWith("/") && !saved.returnTo.startsWith("//") ? saved.returnTo : undefined;
    return { purpose: saved.purpose === "consent" ? "consent" : "login", returnTo, after: saved.after === "invite" ? "invite" : undefined };
  } catch {
    return raw === state ? { purpose: "login" } : null; // 이 배포 전에 저장된 옛 모양(state 문자열만)
  }
}
