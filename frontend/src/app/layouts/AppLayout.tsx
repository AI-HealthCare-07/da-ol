import { useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useMatches } from "react-router";
import { useBack } from "@/shared/lib/useBack";
import { useAuth } from "@/app/providers/AuthProvider";
import { useHeaderPoints } from "@/shared/lib/headerPoints";
import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";
import BackButton from "@/shared/ui/BackButton";
import CoinIcon from "@/shared/ui/CoinIcon";
import TabIcon from "./TabIcon";
import wavingFairy from "@/shared/assets/fairy-wave.webp";

interface RouteHandle {
  tab?: "home" | "meds" | "guides" | "my" | "shop" | "chat";
  title?: string;
  paneTitle?: string; // PC 두 열 화면에서 오른쪽 본문 위에 표시할 제목
  hideChat?: boolean;
  hideDesktopHeader?: boolean;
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
  const back = useBack();
  const { me, startKakao } = useAuth();
  const points = useHeaderPoints();
  const isHome = handle.tab === "home";
  const isDesktop = useMediaQuery(DESKTOP_QUERY);
  const desktopChat = isDesktop && handle.tab === "chat";
  const mobileTitle = !isDesktop && handle.tab ? handle.title : undefined;
  const tabsRef = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement>(null);

  const isManualEntry = matches.at(-1)?.pathname === "/register/manual";
  const [manualKeyboardOpen, setManualKeyboardOpen] = useState(false);

  useLayoutEffect(() => {
    const viewport = window.visualViewport;
    if (!isManualEntry || isDesktop || !viewport) return;
    // iOS에서는 키보드가 열려도 레이아웃 뷰포트 높이는 그대로일 수 있습니다.
    const syncKeyboard = () => {
      const editing = document.activeElement?.matches("input, textarea") ?? false;
      setManualKeyboardOpen((wasOpen) =>
        viewport.scale === 1 && window.innerHeight - viewport.height > 120 && (editing || wasOpen),
      );
    };
    syncKeyboard();
    viewport.addEventListener("resize", syncKeyboard);
    return () => {
      viewport.removeEventListener("resize", syncKeyboard);
      setManualKeyboardOpen(false);
    };
  }, [isManualEntry, isDesktop]);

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
      data-manual-keyboard={isManualEntry && manualKeyboardOpen ? "" : undefined}
      className={`min-h-screen bg-cream [--app-w:480px] lg:pl-[240px] lg:[--app-side:240px] ${handle.wide ? "lg:[--app-w:1120px]" : "lg:[--app-w:720px]"}`}
    >
      <aside className="fixed inset-y-0 left-0 z-10 hidden w-[240px] flex-col gap-2 overflow-y-auto border-r border-line bg-white px-4 pt-6 lg:flex">
        <Link to="/" className="tap mb-4 flex items-center gap-2 px-4 font-brand text-[22.4px] leading-none text-olive-ink">
          <img src="/icons/logo-mark.png" alt="" className="size-[33px]" />
          <span className="translate-y-[4px] lg:translate-y-[5px]">다올</span>
        </Link>
        <NavLink to={register.to} className="tap mb-4 flex items-center justify-center rounded-full bg-olive px-4 py-2 text-[17px] font-bold text-white">
          {register.label}
        </NavLink>
        <nav aria-label="주요 메뉴" className="flex shrink-0 flex-col gap-2">
          {TABS.filter((t) => !t.center).map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                `tap flex items-center gap-2 rounded-xl px-3 text-[17px] ${t.to === "/chat" && !isActive ? "[@media(min-height:700px)]:hidden" : ""} ${isActive ? "bg-leaf-soft font-bold text-olive" : "font-medium text-ink-sub hover:bg-cream"}`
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
            className="group -mx-4 mt-auto hidden [@media(min-height:700px)]:flex shrink-0 flex-col items-center gap-1 pt-4 pb-6 focus-visible:outline-2 focus-visible:-outline-offset-4 focus-visible:outline-olive"
          >
            <span className="relative flex h-10 min-w-32 whitespace-nowrap px-4 items-center justify-center rounded-full bg-olive-soft font-fairy text-[24px] text-olive-ink group-hover:bg-[#dce2bb] after:absolute after:-bottom-1.5 after:size-3 after:rotate-45 after:bg-inherit">
              내 약 물어보기<span className="sr-only"> (AI 챗봇)</span>
            </span>
            <img src={wavingFairy} alt="" width={102} height={120} className="h-[clamp(64px,calc(100dvh-588px),120px)] w-auto drop-shadow-md" />
          </Link>
        )}
      </aside>

      <div className={`mx-auto flex min-h-screen max-w-(--app-w) flex-col ${desktopChat ? "h-dvh" : ""}`}>
        {/* 내 화단과 같은 96px에서 카드가 시작하도록 본문 상단 8px을 제외한 높이를 씁니다. */}
        {isDesktop && handle.tab && !isHome ? (
          <header className="flex h-22 shrink-0 items-center px-7 pt-2">
            <h1 className={handle.tab === "shop" ? "sr-only" : "pt-3 text-[26px] leading-[1.2] font-black"}>{handle.title}</h1>
          </header>
        ) : (
          <header className={`sticky top-0 z-10 flex h-14 items-center justify-between px-5 backdrop-blur ${handle.hideDesktopHeader ? "lg:hidden" : ""} ${isHome ? "bg-olive-soft lg:h-24 lg:bg-cream/95" : "bg-cream/95"}`}>
            {sub && !mobileTitle ? (
              <>
                <BackButton onClick={back} />
                <h1 className={handle.paneTitle ? "text-lg font-bold lg:hidden" : "text-lg font-bold"}>{handle.title}</h1>
                {/* 제목을 가운데에 두려고 뒤로 가기 버튼(48px)만큼 비움 */}
                <span className="w-12 shrink-0" />
              </>
            ) : (
              <>
                <Link to="/" className="tap flex shrink-0 items-center gap-1 font-brand text-[18.8px] leading-none text-olive-ink lg:invisible" aria-label="다올 홈">
                  <img src="/icons/logo-mark.png" alt="" className="size-[26px]" />
                  <span className="translate-y-px">다올</span>
                </Link>
                {mobileTitle && (
                  <h1 className="absolute left-1/2 -translate-x-1/2 translate-y-[1.5px] text-lg font-bold whitespace-nowrap">{mobileTitle}</h1>
                )}
                {isHome && (
                  <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
                    <Link
                      to="/shop"
                      className="tap flex min-w-0 items-center gap-1 font-brand text-[17px] leading-none text-olive-ink lg:gap-1.5 lg:text-xl"
                      aria-label={points === null ? "꽃 상점" : `포인트 ${points}P, 꽃 상점 열기`}
                    >
                      <CoinIcon className="size-6 shrink-0 lg:size-7" />
                      <span className="lg:translate-y-[2px]">{points === null ? "포인트" : `${points}P`}</span>
                    </Link>
                    <Link to="/my" aria-label="마이페이지" className="tap flex shrink-0 items-center justify-center text-olive-ink lg:hidden">
                      <svg aria-hidden="true" viewBox="0 0 32 32" className="size-6 fill-current">
                        <circle cx="16" cy="8.5" r="6" />
                        <path d="M3 26c0-5 5-9 13-9s13 4 13 9c0 2-1 3-3 3H6c-2 0-3-1-3-3Z" />
                      </svg>
                    </Link>
                  </div>
                )}
              </>
            )}
          </header>
        )}

        {me?.is_demo && (
          // 데모 안내 띠 (2차 REQ-USER-014, 와이어프레임 공통)
          <div role="status" className="flex shrink-0 flex-wrap items-center gap-2 border-y border-olive-muted bg-white px-4 py-2 text-base lg:px-7">
            <div className="flex grow basis-[10.5em] flex-wrap items-center gap-x-3 leading-snug text-ink">
              <span className="flex items-center gap-1 font-bold text-olive-ink">
                <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 fill-none stroke-current stroke-2" strokeLinecap="round">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M12 7v5l3 2" />
                </svg>
                둘러보는 중
              </span>
              <span className="break-keep">기록은 24시간 뒤 삭제돼요</span>
            </div>
            <button type="button" className="tap grow rounded-xl border border-olive-line px-2 font-bold text-olive-ink hover:bg-olive-soft lg:grow-0" onClick={startKakao}>
              카카오로 시작하기
            </button>
          </div>
        )}

        <main ref={mainRef} className={`flex-1 pb-[calc(var(--tabs-height,0px)+1.5rem)] ${desktopChat ? "flex min-h-0 flex-col" : ""}`}>
          <Outlet context={handle.paneTitle} />
        </main>
      </div>

      {/* 등록 원(44px)과 양끝 그림(24px)의 폭 차이를 양옆에 나눠 그림 사이 여백을 맞춘다. */}
      <nav
        ref={tabsRef}
        data-keep-text-size
        aria-label="주요 메뉴"
        className="app-bar z-10 grid grid-cols-5 [[data-manual-keyboard]_&]:hidden [&>a:nth-child(2)>span]:-translate-x-[5px] [&>a:nth-child(4)>span]:translate-x-[5px] rounded-t-3xl bg-white shadow-[0_-5px_22px_#493b2110] pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        {TABS.filter((t) => !t.desktopOnly).map((t) => (
          <NavLink key={t.to} to={t.to} end={t.end} className="tap flex items-center justify-center py-2">
            {({ isActive }) => {
              const selected = active(t, isActive);
              return (
                <span className={`grid w-full grid-rows-[32px_20px] place-items-center gap-1 text-center text-sm leading-5 ${selected || t.center ? "font-bold text-olive" : "font-medium text-ink-sub"}`}>
                  <TabIcon to={t.to} selected={selected} />
                  <span className={`whitespace-nowrap ${t.to === "/" || t.to === "/meds" ? "-translate-x-[0.5px]" : ""}`}>
                    {t.center ? "처방 등록" : t.label}
                  </span>
                </span>
              );
            }}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
