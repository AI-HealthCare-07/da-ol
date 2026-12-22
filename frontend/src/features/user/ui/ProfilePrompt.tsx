import { getHealthProfile } from "@/shared/api/healthProfile";
import HealthProfileForm from "./HealthProfileForm";

// 처방 저장 전 건강 프로필 팝업(와이어프레임 화면 연결). 직접 입력(B-1-3)과 인식 결과(B-2)가 같이 씁니다.
// 프로필 입력은 E-2 화면으로 이동하지 않고 지금 화면 위에 덮어서 띄웁니다.(이동하면 저장하려던 약이 사라지기 때문)

export type ProfileStep = "ask" | "form" | null;

/** 저장 전에 건강 프로필을 먼저 물어봐야 하는지.
 * 조회가 실패해도 처방 저장은 막지 않음. 팝업은 가이드를 더 잘 만들기 위한 권유라서, 이것때문에 약 등록이 막히면 안됨. */
export async function needsProfilePrompt(): Promise<boolean> {
  try {
    return !(await getHealthProfile()).is_registered;
  } catch {
    return false;
  }
}

interface Props {
  step: ProfileStep;
  onStep: (step: ProfileStep) => void;
  onContinue: () => void; // [건너뛰고 저장] 또는 프로필 저장 뒤 처방 저장
  isFemale: boolean;
}

export default function ProfilePrompt({ step, onStep, onContinue, isFemale }: Props) {
  if (step === "ask") {
    return (
      <div className="fixed inset-0 z-20 flex items-end justify-center bg-black/40 sm:items-center" onClick={() => onStep(null)}>
        <div className="w-full max-w-[480px] rounded-t-3xl bg-white px-4 py-6 sm:rounded-3xl" onClick={(e) => e.stopPropagation()}>
          <h2 className="text-xl font-bold">건강 프로필을 먼저 입력할까요?</h2>
          <p className="mt-2 text-ink-sub">기저질환·알레르기를 알려 주시면 가이드를 내 상황에 맞게 만들어드려요. 나중에 마이페이지에서 입력해도 돼요.</p>
          <div className="mt-6 grid gap-2">
            <button onClick={() => onStep("form")} className="tap rounded-xl bg-olive py-2 text-lg font-bold text-white">
              프로필 입력하기
            </button>
            <button onClick={onContinue} className="tap rounded-xl bg-surface-muted py-2 text-lg font-bold">
              건너뛰고 저장
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (step === "form") {
    return (
      <div className="fixed inset-0 z-20 overflow-y-auto bg-cream [--app-side:0px] [--app-w:480px]">
        <div className= "mx-auto max-w-[480px] px-4">
          <header className="sticky top-0 z-10 flex h-14 items-center justify-between bg-cream/95">
            <button className="tap text-left text-xl" onClick={() => onStep("ask")} aria-label="뒤로 가기">
              ‹
            </button>
            <h1 className="text-lg font-bold">건강 프로필</h1>
            <span className="w-12" />
          </header>
          <HealthProfileForm initial={null} isFemale={isFemale} submitLabel="저장하고 처방 등록" onSaved={onContinue} />
        </div>
      </div>
    );
  }

  return null;
}
