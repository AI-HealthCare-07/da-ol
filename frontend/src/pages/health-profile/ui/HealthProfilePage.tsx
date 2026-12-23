import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DailyRoutineForm, type DailyRoutineHandle, HealthProfileForm } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { getHealthProfile, type HealthProfile } from "@/shared/api/healthProfile";

// E-2 건강 프로필 (REQ-USER-010, 명세 4장 GET·PUT /users/me/health-profile)
// 생활 일과 섹션(2차, REQ-USER-013)은 프로필 칸 아래에 붙고, 아래 [저장] 하나로 일과 → 프로필 순서로 저장합니다.

export default function HealthProfilePage() {
  const navigate = useNavigate();
  const { me } = useAuth();
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [error, setError] = useState("");
  const routine = useRef<DailyRoutineHandle>(null);
  const changedCount = useRef(0); // 일과 저장으로 바뀐 복용 시각 수(저장 안내에 씀)

  const loading = useRef(false);
  const load = useCallback(() => {
    if (loading.current) return;
    loading.current = true;
    getHealthProfile()
      .then(setProfile)
      .catch((e: unknown) => setError(e instanceof ApiError && e.message ? e.message : "잠시 후 다시 시도해 주세요."))
      .finally(() => { loading.current = false; });
  }, []);

  useEffect(load, [load]);

  if (error) return (
    <div className="mx-4 mt-2 rounded-3xl bg-white px-4 py-6 text-center break-keep shadow-card">
      <div role="alert">
        <p className="text-balance font-bold">건강 프로필을 불러오지 못했어요</p>
        <p className="mt-2 text-balance text-ink-sub">{error}</p>
      </div>
      <button
        type="button"
        className="tap mt-4 rounded-2xl olive-action px-6 font-bold"
        onClick={() => { setError(""); load(); }}
      >
        다시 불러오기
      </button>
    </div>
  );
  if (!profile) return <p role="status" className="px-4 pt-6 text-center text-ink-sub">건강 프로필을 불러오는 중…</p>;

  return (
    <div className="px-4 pt-2">
      <HealthProfileForm
        grouped
        initial={profile}
        isFemale={me?.gender === "female"}
        beforeSave={async () => {
          const r = (await routine.current?.saveIfChanged()) ?? { ok: true, changedCount: 0 };
          changedCount.current = r.changedCount;
          return r.ok;
        }}
        onSaved={() => {
          alert(changedCount.current > 0 ? `저장했어요. 복용 시각 ${changedCount.current}개가 바뀌었어요` : "저장했어요");
          void navigate(-1); // 들어온 곳(마이페이지 등)으로 돌아감. E-2 진입 경로가 여러 곳이라 고정 주소 대신 뒤로 가기
        }}
      >
        <DailyRoutineForm ref={routine} />
      </HealthProfileForm>
    </div>
  );
}
