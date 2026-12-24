import { useLocation, useNavigate } from "react-router";

const parents: Record<string, string> = {
  meds: "/meds",
  guides: "/guides",
  stats: "/garden",
  points: "/shop",
  my: "/my",
  register: "/register",
  scans: "/register",
};

export function useBack() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  return () => {
    // 브라우저 전체 기록에는 다른 사이트도 포함되므로 라우터의 방문 순서를 봅니다.
    if (window.history.state?.idx > 0) void navigate(-1);
    else void navigate(parents[pathname.split("/")[1]] ?? "/", { replace: true });
  };
}
