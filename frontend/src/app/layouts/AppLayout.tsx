import { Link, NavLink, Outlet, useMatches, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { useHeaderPoints } from "@/shared/lib/headerPoints";
import CoinIcon from "@/shared/ui/CoinIcon";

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
  { to: "/my", label: "마이페이지", desktopOnly: true },
  { to: "/shop", label: "꽃 상점" },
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
  const showTabs = !sub || handle.tab === "shop";

  const register = TABS.find((t) => t.center)!;
  const active = (t: (typeof TABS)[number], isActive: boolean) => isActive || (!!t.tab && t.tab === handle.tab);

  return (
    <div
      className={`min-h-screen bg-cream [--app-w:480px] lg:pl-[240px] lg:[--app-side:240px] ${handle.wide ? "lg:[--app-w:1120px]" : "lg:[--app-w:720px]"}`}
    >
      <aside className="fixed inset-y-0 left-0 z-10 hidden w-[240px] flex-col gap-2 overflow-y-auto border-r border-line bg-white px-4 py-6 lg:flex">
        <Link to="/" className="tap mb-4 flex items-center gap-2 px-4 text-2xl font-bold text-leaf">
          <img src="/icons/logo-mark.png" alt="" className="h-[calc(0.89em+2px)] w-auto -translate-y-[calc(0.075em+1px)]" />
          다올
        </Link>
        <NavLink to={register.to} className="tap mb-4 flex items-center justify-center rounded-full bg-leaf px-4 py-2 text-[17px] font-bold text-white">
          {register.label}
        </NavLink>
        <nav aria-label="주요 메뉴" className="flex flex-col gap-2">
          {TABS.filter((t) => !t.center).map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                `tap flex items-center rounded-xl px-4 text-[17px] ${isActive ? "bg-leaf-soft font-bold text-leaf" : "text-ink-sub hover:bg-cream"}`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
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
                <img src="/icons/logo-mark.png" alt="" className="h-[calc(0.89em+2px)] w-auto translate-y-[5px]" />
                <span className="translate-y-[7px]">다올</span>
              </Link>
              {isHome && (
                <div className="@container flex min-w-0 flex-1 items-center justify-end gap-2">
                  <Link
                    to="/points"
                    className="tap flex min-w-0 flex-1 items-center justify-end gap-1 font-semibold tabular-nums text-[#786B5B]"
                    aria-label={points === null ? "포인트 내역" : `포인트 ${points}P, 내역 보기`}
                  >
                    <CoinIcon className="size-8 shrink-0" />
                    {/* 32px 동전의 투명 여백을 뺀 높이에 숫자와 P의 대문자 높이를 맞춤 */}
                    {points === null ? (
                      <span className="text-xl">포인트</span>
                    ) : (
                      <span
                        className="translate-y-px leading-none tracking-tight [font-size-adjust:cap-height_0.77] [text-box:trim-both_cap_alphabetic]"
                        style={{ fontSize: `min(36px, (100cqw - 92px) / ${(String(points).length + 1) * 0.65})` }}
                      >
                        {points}P
                      </span>
                    )}
                  </Link>
                  <Link to="/my" aria-label="마이페이지" className="tap flex shrink-0 items-center justify-center text-white lg:hidden">
                    <svg aria-hidden="true" viewBox="0 0 32 32" className="size-8 fill-current stroke-[#94816B] stroke-[1.5] drop-shadow-[0_1px_1px_#b69c7638]">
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

        <main className={`flex-1 ${showTabs ? "pb-24 lg:pb-6" : "pb-6"}`}>
          <Outlet />
        </main>
      </div>

      {!handle.hideChat && (
        <Link
          to="/chat"
          className={`app-fab ${sub ? "bottom-6" : "bottom-24 lg:bottom-6"} flex h-14 w-14 items-center justify-center rounded-full bg-leaf text-sm font-bold text-white shadow-lg`}
          aria-label="AI 복약 상담"
        >
          상담
        </Link>
      )}

      {/* 360px에서도 탭 사이 8px(gap-2)을 지키려고 탭 안쪽 좌우 여백을 없앰 (docs/fe-code-convention.md 5장) */}
      {showTabs && (
        <nav className="app-bar z-10 flex items-center justify-around gap-2 border-t border-line bg-white px-2 pb-[env(safe-area-inset-bottom)] lg:hidden">
          {TABS.filter((t) => !t.desktopOnly).map((t) => (
            <NavLink
              key={t.to}
              to={t.to}
              end={t.end}
              className={({ isActive }) =>
                t.center
                  ? "tap my-2 flex items-center rounded-full bg-leaf px-2 py-2 text-[15px] font-bold text-white"
                  : `tap flex items-center justify-center text-[15px] ${active(t, isActive) ? "font-bold text-leaf" : "text-ink-sub"}`
              }
            >
              {t.label}
            </NavLink>
          ))}
        </nav>
      )}
    </div>
  );
}
