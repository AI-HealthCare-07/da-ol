import { useLayoutEffect, useRef } from "react";
import { Link, NavLink, Outlet, useMatches, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { useHeaderPoints } from "@/shared/lib/headerPoints";
import CoinIcon from "@/shared/ui/CoinIcon";
import TabIcon from "./TabIcon";
import wavingFairy from "@/shared/assets/fairy-wave.webp";

interface RouteHandle {
  tab?: "home" | "meds" | "guides" | "my" | "shop";
  title?: string;
  hideChat?: boolean;
  wide?: boolean; // 데스크톱 본문을 1120px로 넓힘 (두 칸 화면)
}

const TABS = [
  { to: "/", label: "홈", end: true, tab: "home" }, // tab: 주소가 달라도 이 탭으로 표시할 화면 (내 화단 /garden은 홈)
  { to: "/garden", label: "내 화단", desktopOnly: true },
  { to: "/meds", label: "내 약" },
  { to: "/register", label: "+ 처방 등록", center: true },
  { to: "/guides", label: "가이드" },
  { to: "/chat", label: "챗봇" },
  { to: "/my", label: "마이페이지", desktopOnly: true },
  { to: "/shop", label: "꽃 상점", desktopOnly: true },
];

// 360px 모바일 기준. 1024px(lg) 이상은 하단 탭 대신 왼쪽 세로 탭, 본문은 남은 영역 가운데 최대 720px(두 칸 화면은 1120px) (REQ-NFR-008).
// 본문 폭·세로 탭 폭은 CSS 변수(--app-w, --app-side)로 정해, 화면 아래 고정 줄(app-bar)·떠 있는 버튼(app-fab)이 같이 맞춰집니다.
export default function AppLayout({ sub = false }: { sub?: boolean }) {
  const matches = useMatches();
  const handle = (matches[matches.length - 1]?.handle ?? {}) as RouteHandle;
  const navigate = useNavigate();
  const { me, startKakao } = useAuth();
  const points = useHeaderPoints();
  const isHome = handle.tab === "home";
  const tabsRef = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement>(null);

  // 탭이 줄바꿈되거나 안전 영역이 바뀌어도 고정 입력창과 본문이 탭 위에 오도록 합니다.
  useLayoutEffect(() => {
    const tabs = tabsRef.current;
    const main = mainRef.current;
    if (!tabs || !main) return;
    const syncHeight = () => main.style.setProperty("--tabs-height", `${tabs.offsetHeight}px`);
    syncHeight();
    const observer = new ResizeObserver(syncHeight);
    observer.observe(tabs, { box: "border-box" });
    return () => observer.disconnect();
  }, []);

  const register = TABS.find((t) => t.center)!;
  const active = (t: (typeof TABS)[number], isActive: boolean) => isActive || (!!t.tab && t.tab === handle.tab);

  return (
    <div
      className={`min-h-screen bg-cream [--app-w:480px] lg:pl-[240px] lg:[--app-side:240px] ${handle.wide ? "lg:[--app-w:1120px]" : "lg:[--app-w:720px]"}`}
    >
      <aside className="fixed inset-y-0 left-0 z-10 hidden w-[240px] flex-col gap-2 overflow-y-auto border-r border-line bg-white px-4 pt-6 lg:flex">
        <Link to="/" className="tap mb-4 flex items-center gap-2 px-4 text-2xl font-bold text-leaf">
          <img src="/icons/logo-mark.png" alt="" className="h-[calc(0.89em+2px)] w-auto -translate-y-[calc(0.075em+1px)]" />
          다올
        </Link>
        <NavLink to={register.to} className="tap mb-4 flex items-center justify-center rounded-full bg-leaf px-4 py-2 text-[17px] font-bold text-white">
          {register.label}
        </NavLink>
        <nav aria-label="주요 메뉴" className="flex shrink-0 flex-col gap-2">
          {TABS.filter((t) => !t.center).map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                `tap flex items-center gap-2 rounded-xl px-3 text-[17px] ${t.to === "/chat" ? "[@media(min-height:700px)]:hidden" : ""} ${isActive ? "bg-leaf-soft font-bold text-leaf" : "text-ink-sub hover:bg-cream"}`
              }
            >
              {({ isActive }) => (
                <>
                  <TabIcon to={t.to} selected={isActive} />
                  {t.label}
                </>
              )}
            </NavLink>
          ))}
        </nav>
        {!handle.hideChat && (
          <Link
            to="/chat"
            className="group -mx-4 mt-auto hidden [@media(min-height:700px)]:flex shrink-0 flex-col items-center gap-1 bg-linear-to-b from-transparent to-leaf/10 pt-4 pb-6 focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-leaf"
          >
            <span className="relative flex h-10 min-w-32 whitespace-nowrap px-4 items-center justify-center rounded-full border border-[#c7dfb9] bg-[#e8f3de] text-base font-bold text-[#426638] shadow-sm group-hover:bg-[#dceece] after:absolute after:-bottom-1.5 after:size-3 after:rotate-45 after:border-r after:border-b after:border-inherit after:bg-inherit">
              내 약 물어보기<span className="sr-only"> (AI 챗봇)</span>
            </span>
            <img src={wavingFairy} alt="" width={102} height={120} className="h-[clamp(64px,calc(100dvh-588px),120px)] w-auto drop-shadow-md" />
          </Link>
        )}
      </aside>

      <div className="mx-auto flex min-h-screen max-w-(--app-w) flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center justify-between bg-cream/95 px-4 backdrop-blur">
          {sub ? (
            <>
              <button className="tap text-left text-xl" onClick={() => navigate(-1)} aria-label="뒤로 가기">
                ‹
              </button>
              <h1 className="text-lg font-bold">{handle.title}</h1>
              {/* 제목을 가운데에 두려고 뒤로 가기 버튼(48px)만큼 비움 */}
              <span className="w-12" />
            </>
          ) : (
            <>
              {/* 브랜드 로고(앱 아이콘 + 다올). 아이콘 아랫선 = 한글 글자 아랫선, 윗선은 글자보다 2px 위(높이 0.89em+2px). 데스크톱은 로고가 세로 탭에 있어 자리만 남김 */}
              <Link to="/" className="tap flex shrink-0 items-center gap-1 text-lg font-bold text-leaf lg:invisible" aria-label="다올 홈">
                <img src="/icons/logo-mark.png" alt="" className="h-[calc(0.89em+2px)] w-auto -translate-y-px" />
                <span className="translate-y-px">다올</span>
              </Link>
              {isHome && (
                <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
                  <Link
                    to="/shop"
                    className="tap flex min-w-0 flex-1 items-center justify-end gap-1 text-lg font-semibold tabular-nums text-[#786B5B] lg:gap-1.5 lg:text-[22px]"
                    aria-label={points === null ? "꽃 상점" : `포인트 ${points}P, 꽃 상점 열기`}
                  >
                    <CoinIcon className="size-[22px] shrink-0 lg:size-7" />
                    <span className="translate-y-[2px]">{points === null ? "포인트" : `${points}P`}</span>
                  </Link>
                  <Link to="/my" aria-label="마이페이지" className="tap flex shrink-0 items-center justify-center text-sun lg:hidden">
                    <svg aria-hidden="true" viewBox="0 0 32 32" className="size-[22px] fill-current">
                      <circle cx="16" cy="8.5" r="6" />
                      <path d="M3 26c0-5 5-9 13-9s13 4 13 9c0 2-1 3-3 3H6c-2 0-3-1-3-3Z" />
                    </svg>
                  </Link>
                </div>
              )}
            </>
          )}
        </header>

        {me?.is_demo && (
          // 데모 안내 띠 (2차 REQ-USER-014, 와이어프레임 공통)
          <div role="status" className="flex items-center justify-between gap-2 bg-whitegold-light px-4 py-2 text-[15px]">
            <span className="text-ink">둘러보는 중이에요 · 24시간 뒤 사라져요</span>
            <button type="button" className="tap shrink-0 font-bold text-sun-ink underline underline-offset-4" onClick={startKakao}>
              카카오로 시작하기
            </button>
          </div>
        )}

        <main ref={mainRef} className="flex-1 pb-[calc(var(--tabs-height,0px)+1.5rem)]">
          <Outlet />
        </main>
      </div>

      <nav
        ref={tabsRef}
        aria-label="주요 메뉴"
        className="app-bar z-10 grid grid-cols-5 gap-2 border-t border-line bg-white px-1 pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        {TABS.filter((t) => !t.desktopOnly).map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end} className="tap flex items-center justify-center py-2">
            {({ isActive }) => {
              const selected = active(t, isActive);
              return (
                <span className={`flex flex-col items-center gap-1 text-sm leading-5 ${selected || t.center ? "font-bold text-[#527e46]" : "text-ink-sub"}`}>
                  <TabIcon to={t.to} selected={selected} />
                  {t.center ? "처방 등록" : t.label}
                </span>
              );
            }}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
