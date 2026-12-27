import { useState } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";

// 로그아웃 (REQ-USER-006). 매일 보는 화면 헤더에서 잘못 누르지 않게 마이페이지(E-1)에만 둠 (12/21 결정)
// signOut이 서버 Refresh Token 무효화와 이 기기 알림 구독 삭제까지 합니다.
export default function LogoutSection() {
  const { signOut } = useAuth();
  const navigate = useNavigate();
  const [sending, setSending] = useState(false);

  const logout = async () => {
    setSending(true);
    await signOut();
    navigate("/login", { replace: true });
  };

  return (
    <button
      type="button"
      className="tap mt-6 flex w-full items-center justify-center gap-2 rounded-2xl border border-line bg-white text-lg font-semibold text-ink shadow-card hover:bg-surface-muted"
      onClick={logout}
      disabled={sending}
    >
      <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M9 12h12m-5-5 5 5-5 5" />
      </svg>
      {sending ? "로그아웃하는 중..." : "로그아웃"}
    </button>
  );
}
