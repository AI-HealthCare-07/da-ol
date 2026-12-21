import { Fragment } from "react";
import { Link } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import type { Me } from "@/shared/api/types";
import { dotDate } from "@/shared/lib/date";
import { genderLabel } from "@/shared/lib/user";

// E-1 내 정보 (와이어프레임 E-1, REQ-USER-008: 조회만)
// 내 정보는 AuthProvider가 앱 시작 때 GET /users/me로 받아 둔 값을 씁니다.

// 값이 null이면 그 줄을 숨깁니다(이메일은 카카오에서 받은 경우에만 있음)
const INFO_ROWS: { label: string; value: (me: Me) => string | null }[] = [
  { label: "이메일", value: (me) => me.email },
  { label: "이름", value: (me) => me.name },
  { label: "생년월일", value: (me) => (me.birth_date ? dotDate(me.birth_date) : null) },
  { label: "성별", value: (me) => (me.gender ? genderLabel(me.gender) : null) },
];

type MyTab =
  | { label: string; to: string }  // 누르면 이동하는 탭
  | { label: string; phase: "2차" }  // 아직 없는 탭

// 탭 순서는 요구사항 결정 4-4 기준
const MY_TABS: MyTab[] = [
  { label: "내 정보", to: "/my" },
  { label: "건강 프로필", to: "/my/health" },
  { label: "알림 설정", to: "/my/notifications" },
  { label: "화면 설정", phase: "2차" },
];

const TAB_BASE = "tap shrink-0 rounded-xl border-[1.5px] px-4 text-[16px]";

function TabItem({ tab }: { tab: MyTab }) {
  if (!("to" in tab)) {
    return (
      <span className={`${TAB_BASE} flex items-center gap-1 border-line text-ink-sub opacity-60`}>
        {tab.label}
        <span className="text-[13px]">({tab.phase})</span>
      </span>
    );
  }

  const active = tab.to === "/my";
  return (
    <Link
      to={tab.to}
      aria-current={active ? "page" : undefined}
      className={`${TAB_BASE} flex items-center ${
        active ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"
      }`}
    >
      {tab.label}
    </Link>
  );
}

export default function MyPage() {
  const { me } = useAuth();

  if (!me) return null;

  return (
    <div className="px-5 pt-2">
      <nav className="mb-5 flex flex-wrap gap-2" aria-label="마이페이지 메뉴">
        {MY_TABS.map((t) => (
          <TabItem key={t.label} tab={t} />
        ))}
      </nav>

      <section className="flex items-center gap-4 rounded-2xl bg-white p-5 shadow-sm">
        <div
          className="flex h-16 w-16 shrink-0 items-center justify-center rounded-full bg-leaf-soft text-2xl font-bold text-leaf"
          aria-hidden
        >
          {Array.from(me.nickname)[0]}
        </div>
        <div>
          <p className="text-xl font-bold">{me.nickname}</p>
          <p className="mt-1 text-[16px] text-ink-sub">카카오 계정으로 로그인 중</p>
        </div>
      </section>

      {/* REQ-USER-008 조회 항목. 이름·생년월일·성별은 수정할 수 없어요(REQ-USER-009) */}
      <section className="mt-4 rounded-2xl bg-white p-5 shadow-sm" aria-label="회원 정보">
        <dl className="grid grid-cols-[88px_1fr] gap-y-3 text-lg">
          {INFO_ROWS.map(({ label, value }) => {
            const v = value(me);
            if (v === null) return null;
            return (
              <Fragment key={label}>
                <dt className="text-ink-sub">{label}</dt>
                <dd className="break-all font-bold">{v}</dd>
              </Fragment>
            );
          })}
        </dl>
      </section>
    </div>
  );
}
