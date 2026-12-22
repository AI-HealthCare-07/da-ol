import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getHealthProfile } from "@/shared/api/healthProfile";
import { USE_MOCK } from "@/shared/config/env";

// D-2 상단 배너: 건강 프로필 없이 만든 가이드(used_default_profile: true)일 때만 띄웁니다 (명세 7-1 비고, GUIDE-002).
// 지금도 프로필이 없으면 입력 안내, 가이드를 만든 뒤에 입력했으면 [가이드 다시 만들기]로 반영된다고 안내합니다.

const BANNER = "mb-4 flex items-center justify-between gap-2 break-keep text-balance rounded-2xl bg-whitegold-light px-4 py-2 leading-7 text-sun-ink";

export default function ProfileBanner() {
  const [registered, setRegistered] = useState<boolean | null>(USE_MOCK ? false : null);

  useEffect(() => {
    if (USE_MOCK) return;
    getHealthProfile()
      .then((p) => setRegistered(p.is_registered))
      .catch(() => setRegistered(false));
  }, []);

  if (registered === null) return null;
  if (registered) return <p className={BANNER}>입력한 건강 프로필은 [가이드 다시 만들기]를 누르면 반영돼요</p>;
  return (
    <Link to="/my/health" className={`tap ${BANNER}`}>
      <span>건강 프로필을 입력하면 더 정확한 안내를 받을 수 있어요</span> <span aria-hidden>›</span>
    </Link>
  );
}
