import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getHealthProfile } from "@/shared/api/healthProfile";
import { USE_MOCK } from "@/shared/config/env";

// D-2에서 건강 프로필 없이 만든 가이드에만 표시한다(명세 7-1, GUIDE-002).
type ProfileState = "loading" | "failed" | "registered" | "empty";
const INPUT_HINT = "건강 프로필을 입력하면 더 정확한 안내를 받을 수 있어요";

export default function ProfileBanner() {
  const [state, setState] = useState<ProfileState>(USE_MOCK ? "empty" : "loading");

  useEffect(() => {
    if (state !== "loading") return;
    let active = true;
    getHealthProfile()
      .then(({ is_registered }) => {
        if (active) setState(is_registered ? "registered" : "empty");
      })
      .catch(() => { if (active) setState("failed"); });
    return () => { active = false; };
  }, [state]);

  // 두 안내문을 같은 칸에 겹쳐 실제 글자 크기와 줄바꿈에 맞춰 높이를 확보한다.
  return (
    <div className="mb-4 grid min-h-12 items-center rounded-2xl bg-whitegold-light px-4 text-balance leading-7 break-keep text-sun-ink [&>*]:col-start-1 [&>*]:row-start-1">
      <p className={`py-2 ${state === "registered" ? "" : "invisible"}`}>
        입력한 건강 프로필은 <span className="whitespace-nowrap">[가이드 다시 만들기]를</span> 누르면 반영돼요
      </p>
      {state === "empty" ? (
        <Link to="/my/health" className="tap flex items-center justify-between gap-2 py-2">
          <span>{INPUT_HINT}</span>
          <span aria-hidden>›</span>
        </Link>
      ) : (
        <div className="invisible flex items-center gap-2 py-2"><span>{INPUT_HINT}</span>›</div>
      )}
      {state === "loading" && <p role="status">건강 프로필을 확인하고 있어요</p>}
      {state === "failed" && (
        <div className="flex items-center justify-between gap-2">
          <p role="alert">건강 프로필을 확인하지 못했어요</p>
          <button type="button" className="tap shrink-0 font-bold underline underline-offset-4" onClick={() => setState("loading")}>
            다시 시도
          </button>
        </div>
      )}
    </div>
  );
}
