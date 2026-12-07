import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getHealthProfile } from "@/shared/api/healthProfile";
import { USE_MOCK } from "@/shared/config/env";

// D-2 상단 배너: 건강 프로필 없이 만든 가이드(used_default_profile: true)일 때만 띄웁니다 (명세 7-1 비고, GUIDE-002).
// 지금도 프로필이 없으면 입력 안내, 가이드를 만든 뒤에 입력했으면 다음 처방부터 반영된다고 알려요(다시 만들기는 2차).

export default function ProfileBanner() {
  const [registered, setRegistered] = useState<boolean | null>(USE_MOCK ? false : null);

  useEffect(() => {
    if (USE_MOCK) return;
    getHealthProfile()
      .then((p) => setRegistered(p.is_registered))
      .catch(() => setRegistered(false));
  }, []);

  if (registered === null) return null;
  if (registered) return <p>입력한 건강 프로필은 다음 처방 가이드부터 반영돼요</p>;
  return (
    <p>
      <Link to="/my/health" className="tap">
        건강 프로필을 입력하면 더 정확한 안내를 받을 수 있어요
      </Link>
    </p>
  );
}
