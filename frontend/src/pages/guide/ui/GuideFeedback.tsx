import { useEffect, useState } from "react";
import guideFairy from "@/shared/assets/fairy-guide.webp";
import wavingFairy from "@/shared/assets/fairy-wave.webp";
import sadFairy from "@/shared/assets/fairy-sad.webp";
import { ApiError } from "@/shared/api/client";
import LoadStatus from "@/shared/ui/LoadStatus";
import {
  getGuideFeedback,
  putGuideFeedback,
  REASON_LABELS,
  REASON_TEXT_MAX,
  type FeedbackReason,
  type FeedbackRequest,
  type FeedbackResponse,
} from "../api/feedback";

// D-2 하단 만족도 평가 (2차, REQ-GUIDE-008, 명세 7-B). 다 만든 가이드에만 보입니다.
// '도움됨'은 누르면 바로 저장, '아쉬움'은 사유(고르지 않아도 됨)와 '기타' 글을 받은 뒤 [보내기]로 저장합니다.
// 가이드 하나에 평가 1개라 다시 남기면 덮어씁니다([바꾸기]).

const REASONS = Object.keys(REASON_LABELS) as FeedbackReason[];

function summary(saved: FeedbackResponse): string {
  if (saved.rating === "helpful") return "도움됨";
  const reason = saved.reason ? ` · ${REASON_LABELS[saved.reason]}` : "";
  return `아쉬움${reason}`;
}

export default function GuideFeedback({ guideId }: { guideId: number }) {
  const [saved, setSaved] = useState<FeedbackResponse | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [editing, setEditing] = useState(false);
  const [notHelpful, setNotHelpful] = useState(false); // '아쉬움'을 눌러 사유를 고르는 중
  const [reason, setReason] = useState<FeedbackReason | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    getGuideFeedback(guideId)
      .then((res) => alive && setSaved(res))
      .catch(() => alive && setLoadFailed(true));
    return () => {
      alive = false;
    };
  }, [guideId, loadAttempt]);

  const send = async (body: FeedbackRequest) => {
    setSending(true);
    setError("");
    try {
      setSaved(await putGuideFeedback(guideId, body));
      setEditing(false);
      setNotHelpful(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "의견을 보내지 못했어요. 다시 시도해 주세요");
    } finally {
      setSending(false);
    }
  };

  const startEdit = () => {
    setError("");
    setReason(saved?.reason ?? null);
    setText(saved?.reason_text ?? "");
    setNotHelpful(saved?.rating === "not_helpful");
    setEditing(true);
  };

  if (!saved) {
    return (
      <section aria-label="가이드 평가" className="mt-6 rounded-2xl bg-leaf-soft">
        {loadFailed ? (
          <LoadStatus
            error="이전에 남긴 평가를 불러오지 못했어요"
            onRetry={() => {
              setLoadFailed(false);
              setLoadAttempt((n) => n + 1);
            }}
          />
        ) : <LoadStatus />}
      </section>
    );
  }

  const done = saved.rating !== null && !editing;
  // 투명 여백을 제외한 새싹 끝~발끝이 세 자세 모두 이미지 칸 높이의 약 87.5%가 되도록 맞춥니다.
  const fairy = done
    ? { src: wavingFairy, size: "h-[92.1%] -translate-y-[0.8%]" }
    : notHelpful
      ? { src: sadFairy, size: "h-[107.7%]" }
      : { src: guideFairy, size: "h-[95.6%]" };
  const choice = (selected: boolean) =>
    `tap rounded-xl border-[1.5px] px-1 py-2 text-base leading-snug break-keep ${selected ? "border-olive bg-leaf-soft font-bold text-olive-ink" : "border-line bg-white"}`;

  return (
    <section aria-label="가이드 평가" className="mt-6 flex items-start gap-3 rounded-2xl bg-leaf-soft p-3 sm:gap-4 sm:p-4">
      <div className="mt-2 flex h-16 w-12 shrink-0 items-center justify-center min-[360px]:h-20 min-[360px]:w-16 sm:h-24 sm:w-20">
        <img src={fairy.src} alt="" className={`w-auto max-w-none shrink-0 ${fairy.size}`} />
      </div>
      <div className="relative min-w-0 flex-1 rounded-2xl bg-white p-3 text-center sm:p-4 before:absolute before:top-9 before:-left-1.5 before:size-3 before:rotate-45 before:bg-white">
        {done ? (
          <>
            <div role="status" className="break-keep">
              <p className="font-fairy text-[21.5px] leading-snug">의견 감사합니다!</p>
              <p className="mt-1 text-ink-sub">더 나은 안내를 만드는 데 쓸게요</p>
            </div>
            <p className="mt-3 text-base text-ink-sub">남긴 의견: {summary(saved)}</p>
            <button type="button" className="tap font-bold text-olive-ink underline" onClick={startEdit}>
              바꾸기
            </button>
          </>
        ) : (
          <fieldset disabled={sending} className="min-w-0">
            <legend className={`w-full font-fairy leading-snug break-keep text-balance ${notHelpful ? "text-xl" : "text-[21px]"}`}>
              {notHelpful ? "어떤 점이 아쉬웠나요?" : "이 가이드가 도움이 되었나요?"}
            </legend>
            {notHelpful ? (
              <>
                <p className="mt-1 text-base text-ink-sub">(고르지 않아도 돼요)</p>
                {/* 긴 사유의 한 단어와 여백을 확보하기 어려우면 한 열로 표시한다. */}
                <div className="mt-3 grid grid-cols-[repeat(auto-fit,minmax(max(5.5em,calc(50%_-_4px)),1fr))] gap-2">
                  {REASONS.map((r) => (
                    <button
                      key={r}
                      type="button"
                      aria-pressed={reason === r}
                      className={choice(reason === r)}
                      onClick={() => setReason(reason === r ? null : r)}
                    >
                      {REASON_LABELS[r]}
                    </button>
                  ))}
                </div>
                {reason === "etc" && (
                  <label className="mt-3 block">
                    <span className="sr-only">아쉬운 점 적기</span>
                    <textarea
                      value={text}
                      maxLength={REASON_TEXT_MAX}
                      rows={3}
                      placeholder="아쉬운 점을 적어 주세요"
                      onChange={(e) => setText(e.target.value)}
                      className="block w-full rounded-xl border-[1.5px] border-olive-line p-3 focus:border-olive"
                    />
                    <span className="mt-1 block text-right text-base text-ink-sub tabular-nums">{text.length}/{REASON_TEXT_MAX}</span>
                  </label>
                )}
                <button
                  type="button"
                  className="tap mt-3 w-full rounded-xl bg-olive text-lg font-bold text-white"
                  onClick={() => void send({
                    rating: "not_helpful",
                    reason,
                    reason_text: reason === "etc" && text.trim() ? text.trim() : null,
                  })}
                >
                  {sending ? "보내는 중..." : "보내기"}
                </button>
              </>
            ) : (
              <div className="mt-3 grid grid-cols-2 gap-2">
                <button type="button" className={choice(false)} onClick={() => void send({ rating: "helpful", reason: null, reason_text: null })}>
                  도움됨
                </button>
                <button type="button" className={choice(false)} onClick={() => { setError(""); setNotHelpful(true); }}>
                  아쉬움
                </button>
              </div>
            )}
            {error && <p role="alert" className="mt-2 text-balance break-keep text-error">{error}</p>}
            <div className="mt-2 flex flex-wrap justify-center gap-3 text-base text-ink-sub empty:hidden">
              {notHelpful && (
                <button type="button" className="tap" onClick={() => { setError(""); setNotHelpful(false); }}>
                  이전
                </button>
              )}
              {editing && (
                <button type="button" className="tap" onClick={() => setEditing(false)}>
                  그대로 두기
                </button>
              )}
            </div>
          </fieldset>
        )}
      </div>
    </section>
  );
}
