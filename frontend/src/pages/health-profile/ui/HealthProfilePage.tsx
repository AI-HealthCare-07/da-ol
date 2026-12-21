import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DailyRoutineForm, HealthProfileForm } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { getHealthProfile, type HealthProfile } from "@/shared/api/healthProfile";

// E-2 건강 프로필 (REQ-USER-010, 명세 4장 GET·PUT /users/me/health-profile)
// 생활 일과 섹션(2차, REQ-USER-013)은 프로필 칸 아래에 붙고 따로 저장합니다.

export default function HealthProfilePage() {
  const navigate = useNavigate();
  const { me } = useAuth();
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getHealthProfile()
      .then(setProfile)
      .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "불러오지 못했어요. 다시 시도해 주세요"));
  }, []);

  if (error) return <p className="px-5 pt-6 text-[#c0502a]">{error}</p>;
  if (!profile) return <p className="px-5 pt-6 text-ink-sub">불러오는 중…</p>;

  return (
    <div className="px-5 pt-2">
      <HealthProfileForm
        initial={profile}
        isFemale={me?.gender === "female"}
        submitLabel="프로필 저장" // 아래 생활 일과는 [일과 저장]으로 따로 저장해서 구분
        onSaved={() => {
          alert("저장했어요");
          void navigate(-1); // 들어온 곳(마이페이지 등)으로 돌아감. E-2 진입 경로가 여러 곳이라 고정 주소 대신 뒤로 가기
        }}
      >
        <DailyRoutineForm />
      </HealthProfileForm>
    </div>
  );
}
