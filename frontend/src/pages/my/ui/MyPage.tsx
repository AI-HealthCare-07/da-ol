import { Link } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import type { Me } from "@/shared/api/types";
import { dotDate } from "@/shared/lib/date";
import { genderLabel } from "@/shared/lib/user";
import LogoutSection from "./LogoutSection";
import ProfileEditCard from "./ProfileEditCard";
import WithdrawSection from "./WithdrawSection";

// E-1 내 정보 (와이어프레임 E-1, REQ-USER-008·009·011)
// 내 정보는 AuthProvider가 앱 시작 때 GET /users/me로 받아 둔 값을 씁니다.

// 값이 null이면 그 줄을 숨깁니다(이메일은 카카오에서 받은 경우에만 있음)
const INFO_ROWS: { label: string; wrap?: boolean; value: (me: Me) => string | null }[] = [
  { label: "이메일", wrap: true, value: (me) => me.email },
  { label: "이름", value: (me) => me.name },
  { label: "생년월일", value: (me) => (me.birth_date ? dotDate(me.birth_date) : null) },
  { label: "성별", value: (me) => (me.gender ? genderLabel(me.gender) : null) },
];

const SETTINGS = [
  { label: "건강 프로필", to: "/my/health", icon: "M12 21S2 15 2 8a5 5 0 0 1 10-1 5 5 0 0 1 10 1c0 7-10 13-10 13ZM5 12h4l2-3 2 6 2-3h4" },
  { label: "알림 설정", to: "/my/notifications", icon: "M6 9a6 6 0 0 1 12 0q0 5 2 7v1H4v-1q2-2 2-7M10 20q2 2 4 0" },
  { label: "화면 설정", to: "/my/display", icon: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0" },
];

function SettingsMenu() {
  return (
    <nav aria-label="마이페이지 메뉴" className="divide-y divide-line rounded-3xl bg-white px-4 shadow-card">
      {SETTINGS.map(({ label, to, icon }) => {
        const content = (
          <>
            <svg aria-hidden="true" viewBox="0 0 24 24" className={`size-10 shrink-0 rounded-xl p-2 ${to ? "bg-leaf-soft text-olive" : "bg-surface-muted text-ink-sub"}`} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d={icon} />
            </svg>
            {label}
          </>
        );
        const row = "flex min-h-16 items-center gap-4 py-2 text-lg font-bold max-[359px]:gap-2";
        return to ? (
          <Link key={to} to={to} className={`${row} hover:text-olive`}>
            {content}
            <svg aria-hidden="true" viewBox="0 0 20 20" className="ml-auto size-5 shrink-0 text-olive">
              <path d="m7 4 6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </Link>
        ) : (
          <span key={label} className={`${row} text-ink-sub`}>
            {content}
            <span className="ml-auto rounded-full bg-surface-muted px-2 py-1 text-base font-medium">준비 중</span>
          </span>
        );
      })}
    </nav>
  );
}

export default function MyPage() {
  const { me, applyMe, signOut, startKakao } = useAuth();

  if (!me) return null;

  return (
    <div className="px-4 pt-2 pb-20">
      <h1 className="mb-4 text-[30px] leading-tight font-black max-[359px]:text-2xl">마이페이지</h1>
      <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
        <div className="min-w-0 rounded-3xl bg-white shadow-card">
          <ProfileEditCard
            profile={me}
            onUpdated={applyMe}
            onStartKakao={() => void startKakao()}
          />

          {/* REQ-USER-008 조회 항목. 이름·생년월일·성별은 수정할 수 없어요(REQ-USER-009) */}
          <section className="px-4" aria-label="회원 정보">
            <dl className="divide-y divide-line py-2 text-[17px] empty:hidden">
              {INFO_ROWS.map(({ label, value, wrap }) => {
                const v = value(me);
                if (v === null) return null;
                return (
                  <div key={label} className={`flex items-baseline justify-between gap-x-4 gap-y-1 py-2 ${wrap ? "flex-wrap" : ""}`}>
                    <dt className="shrink-0 text-ink-sub">{label}</dt>
                    <dd className={`min-w-0 font-bold tabular-nums [overflow-wrap:anywhere] ${wrap ? "max-w-full text-balance" : "text-right"}`}>
                      {wrap ? v.split(/(?<=[.@])/).map((part, i) => (
                        <span key={i}>{i > 0 && <wbr />}{part}</span>
                      )) : v}
                    </dd>
                  </div>
                );
              })}
            </dl>
          </section>
        </div>
        <div className="min-w-0">
          <SettingsMenu />
          <LogoutSection />

          <WithdrawSection
            profile={me}
            onSignOut={signOut}
            onStartKakao={() => void startKakao()}
          />
        </div>
      </div>
    </div>
  );
}
