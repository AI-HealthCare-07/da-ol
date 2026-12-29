import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { notifyMedicationStatus } from "../medicationStatus";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import {
  getPrescriptionGuides,
  isDone,
  regenerateGuides,
  retryGuides,
  type GuideRetryResponse,
  type InProgress,
  type DatedSource,
  type GuideResponse,
} from "../api/guide";
import fairyFace from "@/shared/assets/fairy-face.png";
import GuideFeedback from "./GuideFeedback";
import GuideFooter from "./GuideFooter";
import GuideRegenerate from "./GuideRegenerate";
import LifestyleGuide from "./LifestyleGuide";
import MedicationGuide from "./MedicationGuide";
import ProfileBanner from "./ProfileBanner";

// D-2 복약·생활습관 가이드 (REQ-GUIDE-001·002·006·007, REQ-VERI-001·004, 명세 7-1)
// 두 가이드가 모두 completed·completed_with_replacements·failed가 될 때까지 2초마다 조회합니다.
// 탭마다 자기 가이드의 status로 진행 중·본문·실패 화면을 고릅니다. 없는 처방(404)은 내 약 목록으로 이동합니다.

const POLL_MS = 2000;
type Tab = "medication" | "lifestyle";

/** 하단 출처는 지금 보고 있는 탭의 가이드가 완성됐을 때만 */
function activeSources(data: GuideResponse, tab: Tab): DatedSource[] {
  const guide = tab === "medication" ? data.medication : data.lifestyle;
  return "content" in guide ? guide.content.sources : [];
}

/** 만족도 평가(2차, GUIDE-008)는 지금 보고 있는 탭의 가이드가 완성됐을 때만 */
function ratableGuideId(data: GuideResponse, tab: Tab): number | null {
  const guide = tab === "medication" ? data.medication : data.lifestyle;
  return "content" in guide ? guide.guide_id : null;
}

// 202에는 본문이 없으므로 진행 중인 탭만 교체하고 완료된 탭은 유지한다.
function progressOf({ guide_id, status }: GuideRetryResponse[Tab]): InProgress | null {
  return status === "generating" || status === "verifying" ? { guide_id, status } : null;
}

export default function GuidePage() {
  const { prescriptionId: param } = useParams();
  const prescriptionId = Number(param);
  const { state } = useLocation();
  const prescription = state?.guidePrescription;
  const navigate = useNavigate();
  const { me, startKakao } = useAuth();
  const [data, setData] = useState<GuideResponse | null>(null);
  const [sending, setSending] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [tab, setTab] = useState<Tab>("medication");
  const [pollRound, setPollRound] = useState(0); // [다시 시도]·[다시 만들기]가 받아들여지면 조회를 다시 시작
  const regenerating = useRef(new Set<Tab>());

  // 다시 만든 본문이 열릴 때만 하단 버튼에 남은 스크롤을 되돌린다.
  useLayoutEffect(() => {
    if (!data) return;
    for (const pending of regenerating.current) {
      const guide = data[pending];
      if (!isDone(guide.status)) continue;
      regenerating.current.delete(pending);
      if (pending === tab && "content" in guide) window.scrollTo({ top: 0, behavior: "instant" });
    }
  }, [data, tab]);

  const medicationStatus = data?.medication.status;
  useEffect(() => {
    if (medicationStatus) notifyMedicationStatus(prescriptionId, medicationStatus);
  }, [prescriptionId, medicationStatus]);

  useEffect(() => {
    if (!Number.isInteger(prescriptionId)) {
      void navigate("/meds", { replace: true });
      return;
    }
    const ctrl = new AbortController();
    let timer: number | undefined;
    let canRetryPoll = false;

    const tick = async () => {
      try {
        const res = await getPrescriptionGuides(prescriptionId, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setData(res);
        canRetryPoll = true;
        if (!isDone(res.medication.status) || !isDone(res.lifestyle.status)) timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (ctrl.signal.aborted) return;
        if (e instanceof ApiError && e.status === 404) {
          void navigate("/meds", { replace: true });
        } else if (canRetryPoll) {
          // 진행 상태를 받던 중 일시적으로 끊기면 한 번만 자동 재조회한다.
          canRetryPoll = false;
          timer = window.setTimeout(tick, POLL_MS);
        } else {
          setLoadFailed(true);
        }
      }
    };
    void tick();
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [prescriptionId, pollRound, navigate]);

  const restartPolling = () => {
    setLoadFailed(false);
    setPollRound((n) => n + 1);
  };
  // 재시도는 처방 단위이므로 전송 중 탭을 바꿔도 중복 요청을 막는다.
  const requestGeneration = async (action: "retry" | "regenerate") => {
    if (sending) return;
    setSending(true);
    try {
      const request = action === "retry" ? retryGuides : regenerateGuides;
      const accepted = await request(prescriptionId);
      if (action === "regenerate") {
        for (const key of ["medication", "lifestyle"] as const) {
          if (!isDone(accepted[key].status)) regenerating.current.add(key);
        }
      }
      setData((prev) => prev && ({
        ...prev,
        medication: progressOf(accepted.medication) ?? prev.medication,
        lifestyle: progressOf(accepted.lifestyle) ?? prev.lifestyle,
      }));
    } catch (e) {
      // 다른 곳에서 이미 상태가 변경된 경우도 현재 상태를 다시 조회한다.
      const conflict = action === "retry" ? "GUIDE_NOT_FAILED" : "GUIDE_NOT_COMPLETED";
      if (!(e instanceof ApiError && e.code === conflict)) throw e;
    } finally {
      setSending(false);
    }
    restartPolling();
  };
  const retryProps = { sending, onRetry: () => requestGeneration("retry") };
  const loadError = loadFailed && (
    <div className="mb-4 rounded-3xl bg-white px-4 py-6 text-center shadow-card">
      <p role="alert" className="text-balance break-keep font-bold">
        {data ? "가이드 진행 상황을 확인하지 못했어요" : "가이드를 불러오지 못했어요"}
      </p>
      <button type="button" className="tap mt-4 rounded-2xl olive-action px-6 font-bold" onClick={restartPolling}>
        다시 불러오기
      </button>
    </div>
  );
  const feedbackGuideId = data ? ratableGuideId(data, tab) : null;
  // 두 탭이 공유하는 처방별 남은 횟수는 복약 응답에만 들어온다.
  const regenLeft =
    data && "regen_left" in data.medication && (tab === "medication" || "content" in data.lifestyle)
      ? data.medication.regen_left
      : null;

  return (
    <div className="px-4 pt-2 pb-6 [overflow-wrap:anywhere]">
      {prescription?.id === prescriptionId && (
        <div className="mb-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 lg:hidden">
          <h2 className="min-w-0 text-xl font-extrabold break-keep text-olive-ink max-[359px]:text-lg">{prescription.hospital}</h2>
          <p className="text-base whitespace-nowrap text-ink-sub tabular-nums">{prescription.date}</p>
        </div>
      )}
      {!data ? (
        loadError || <p role="status" className="py-6 text-center text-ink-sub">불러오는 중...</p>
      ) : (
        <>
          {data.used_default_profile === true && <ProfileBanner />}
          <div className="mb-4 grid grid-cols-2 rounded-[18px] bg-surface-muted p-1">
            {([
              { value: "medication", label: "복약 가이드" },
              { value: "lifestyle", label: "생활습관 가이드" },
            ] as const).map((t) => (
              <button
                key={t.value}
                type="button"
                aria-pressed={tab === t.value}
                onClick={() => setTab(t.value)}
                className={`tap rounded-[15px] ${
                  tab === t.value ? "bg-olive font-bold text-white" : "text-ink-sub hover:bg-cream"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
          {loadError}
          {loadFailed && !isDone(data[tab].status) ? null : tab === "medication" ? (
            <MedicationGuide guide={data.medication} {...retryProps} />
          ) : (
            <LifestyleGuide guide={data.lifestyle} {...retryProps} />
          )}
          {feedbackGuideId !== null && <GuideFeedback key={feedbackGuideId} guideId={feedbackGuideId} />}
        </>
      )}
      <Link to="/chat" className="tap mx-auto mt-6 flex w-fit items-center gap-2 rounded-lg text-lg font-bold text-olive-ink hover:underline focus-visible:underline">
        {/* 삼면도의 첫 번째 얼굴만 표시 */}
        <span aria-hidden="true" className="h-12 w-10 shrink-0 overflow-hidden">
          <img src={fairyFace} alt="" loading="lazy" className="h-16 w-auto max-w-none -translate-x-4 -translate-y-2" />
        </span>
        챗봇에게 더 물어보기
        <svg aria-hidden="true" viewBox="0 0 20 20" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="m7 4 6 6-6 6" />
        </svg>
      </Link>
      {regenLeft !== null &&
        (me?.is_demo ? (
          // 데모 회원은 다시 만들기가 막혀 있어요(403 DEMO_NOT_ALLOWED, USER-014)
          <DemoKakaoNotice
            className="mt-6"
            message="가이드 다시 만들기는 카카오로 시작하면 쓸 수 있어요"
            onStart={startKakao}
          />
        ) : (
          <GuideRegenerate regenLeft={regenLeft} sending={sending} onRegenerate={() => requestGeneration("regenerate")} />
        ))}
      {data && <GuideFooter sources={activeSources(data, tab)} disclaimer={data.disclaimer} />}
    </div>
  );
}
