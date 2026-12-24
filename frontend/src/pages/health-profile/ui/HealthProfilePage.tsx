import { useCallback, useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";
import { useBack } from "@/shared/lib/useBack";
import { useAuth } from "@/app/providers/AuthProvider";
import { DailyRoutineForm, type DailyRoutineHandle, HealthProfileForm } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { getHealthProfile, type HealthProfile } from "@/shared/api/healthProfile";

// E-2 건강 프로필 (REQ-USER-010, 명세 4장 GET·PUT /users/me/health-profile)
// 생활 일과 섹션(2차, REQ-USER-013)은 프로필 칸 아래에 붙고, 아래 [저장] 하나로 일과 → 프로필 순서로 저장합니다.

export default function HealthProfilePage() {
  const back = useBack();
  const { me } = useAuth();
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [error, setError] = useState("");
  const routine = useRef<DailyRoutineHandle>(null);
  const form = useRef<{ isDirty: () => boolean }>(null);
  const saved = useRef(false);
  const success = useRef<HTMLDialogElement>(null);
  const [saveMessage, setSaveMessage] = useState("");
  const leaveDialog = useRef<HTMLDialogElement>(null);
  const blocker = useBlocker(({ currentLocation, nextLocation }) =>
    !saved.current && currentLocation.pathname !== nextLocation.pathname
    && !!(form.current?.isDirty() || routine.current?.isDirty()),
  );
  useEffect(() => {
    if (blocker.state === "blocked") leaveDialog.current?.showModal();
    else leaveDialog.current?.close();
  }, [blocker.state]);
  const [routineState, setRoutineState] = useState<"loading" | "failed" | "ready">("loading");
  // 프로필만 재시도할 때도 가장 최근에 저장한 일과의 결과를 유지한다.
  const changedCount = useRef<number | null>(null);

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
        ref={form}
        grouped
        initial={profile}
        submitDisabled={routineState === "loading"}
        submitLabel={routineState === "failed" ? "건강 프로필만 저장" : "저장"}
        isFemale={me?.gender === "female"}
        beforeSave={async () => {
          const result = await routine.current?.saveIfChanged();
          if (result && !result.ok) return { ok: false };
          if (result?.changedCount !== undefined) changedCount.current = result.changedCount;
          const count = changedCount.current;
          return {
            ok: true,
            savedNotice: count === null ? undefined : count > 0
              ? `생활 일과를 저장했고 복용 시각 ${count}개가 바뀌었어요.`
              : "생활 일과를 저장했어요. 바뀐 복용 시각은 없어요.",
          };
        }}
        onSaved={() => {
          saved.current = true;
          setSaveMessage(routineState === "failed"
            ? "건강 프로필만 저장했어요. 생활 일과는 그대로예요."
            : changedCount.current
              ? `저장했어요. 복용 시각 ${changedCount.current}개가 바뀌었어요.`
              : "건강 프로필을 저장했어요.");
          success.current?.showModal();
        }}
      >
        {(saving) => <DailyRoutineForm ref={routine} saving={saving} onLoadState={setRoutineState} />}
      </HealthProfileForm>
      <dialog ref={success} aria-labelledby="saved-title" onClose={back}
        className="m-auto w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white p-5 text-center text-ink shadow-card backdrop:bg-ink/40">
        <h2 id="saved-title" className="text-xl font-bold text-balance break-keep">{saveMessage}</h2>
        <button type="button" className="tap mt-5 w-full rounded-2xl olive-action font-bold" onClick={() => success.current?.close()}>확인</button>
      </dialog>
      <dialog ref={leaveDialog} aria-labelledby="leave-title" onCancel={() => blocker.reset?.()}
        className="m-auto w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white p-5 text-ink shadow-card backdrop:bg-ink/40">
        <h2 id="leave-title" className="text-xl font-bold break-keep">저장하지 않고 나갈까요?</h2>
        <p className="mt-2 break-keep text-ink-sub">저장하지 않은 변경 내용이 사라져요.</p>
        <div className="mt-5 grid grid-cols-2 gap-2 font-bold">
          <button type="button" className="tap rounded-2xl bg-olive text-white" onClick={() => blocker.reset?.()}>계속 작성</button>
          <button type="button" className="tap rounded-2xl bg-surface-muted" onClick={() => blocker.proceed?.()}>나가기</button>
        </div>
      </dialog>
    </div>
  );
}
