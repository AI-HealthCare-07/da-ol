import { useEffect, useState } from "react";
import { ApiError } from "@/shared/api/client";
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
      .catch(() => alive && setSaved({ rating: null, reason: null, reason_text: null, updated_at: null }));
    return () => {
      alive = false;
    };
  }, [guideId]);

  const send = async (body: FeedbackRequest) => {
    setSending(true);
    setError("");
    try {
      setSaved(await putGuideFeedback(guideId, body));
      setEditing(false);
      setNotHelpful(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "잠시 후 다시 시도해 주세요");
    } finally {
      setSending(false);
    }
  };

  const startEdit = () => {
    setReason(saved?.reason ?? null);
    setText(saved?.reason_text ?? "");
    setNotHelpful(saved?.rating === "not_helpful");
    setEditing(true);
  };

  if (!saved) return null; // 불러오는 중에는 자리를 비워 둠

  if (saved.rating && !editing) {
    return (
      <section className="mt-6 rounded-2xl bg-white p-5 text-center shadow-sm">
        <p className="text-lg font-bold">의견 고마워요</p>
        <p className="mt-1 text-ink-sub">더 나은 안내를 만드는 데 쓸게요</p>
        <p className="mt-3 text-[15px] text-ink-sub">남긴 의견: {summary(saved)}</p>
        <button type="button" className="tap mt-3 text-[15px] font-bold text-leaf underline" onClick={startEdit}>
          바꾸기
        </button>
      </section>
    );
  }

  const choice = (selected: boolean) =>
    `tap rounded-xl border-[1.5px] ${selected ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`;

  return (
    <section className="mt-6 rounded-2xl bg-white p-5 shadow-sm">
      <p className="text-center text-lg font-bold">이 가이드가 도움이 되었나요?</p>
      <div className="mt-4 grid grid-cols-2 gap-2">
        <button
          type="button"
          className={choice(false)}
          disabled={sending}
          onClick={() => void send({ rating: "helpful", reason: null, reason_text: null })}
        >
          도움됨
        </button>
        <button type="button" aria-pressed={notHelpful} className={choice(notHelpful)} onClick={() => setNotHelpful(true)}>
          아쉬움
        </button>
      </div>

      {notHelpful && (
        <div className="mt-4 space-y-3">
          <p className="text-[15px] text-ink-sub">어떤 점이 아쉬웠나요? (고르지 않아도 돼요)</p>
          <div className="grid grid-cols-2 gap-2">
            {REASONS.map((r) => (
              <button
                key={r}
                type="button"
                aria-pressed={reason === r}
                className={`${choice(reason === r)} px-2 text-[15px]`}
                onClick={() => setReason(reason === r ? null : r)}
              >
                {REASON_LABELS[r]}
              </button>
            ))}
          </div>
          {reason === "etc" && (
            <label className="block">
              <span className="sr-only">아쉬운 점 적기</span>
              <textarea
                value={text}
                maxLength={REASON_TEXT_MAX}
                rows={3}
                placeholder="아쉬운 점을 적어 주세요"
                onChange={(e) => setText(e.target.value)}
                className="w-full rounded-xl border-[1.5px] border-line p-3 text-[16px]"
              />
              <span className="block text-right text-[13px] text-ink-sub">
                {text.length}/{REASON_TEXT_MAX}
              </span>
            </label>
          )}
          <button
            type="button"
            className="tap w-full rounded-xl bg-leaf py-3.5 text-lg font-bold text-white"
            disabled={sending}
            onClick={() =>
              void send({
                rating: "not_helpful",
                reason,
                reason_text: reason === "etc" && text.trim() ? text.trim() : null,
              })
            }
          >
            {sending ? "보내는 중..." : "보내기"}
          </button>
        </div>
      )}

      {editing && (
        <button type="button" className="tap mt-3 w-full text-[15px] text-ink-sub" onClick={() => setEditing(false)}>
          그대로 두기
        </button>
      )}
      {error && (
        <p role="alert" className="mt-2 text-center text-[15px] text-sun-ink">
          {error}
        </p>
      )}
    </section>
  );
}
