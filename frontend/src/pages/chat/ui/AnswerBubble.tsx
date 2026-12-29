import type { Ref } from "react";
import { Link } from "react-router";
import type { AssistantMessage } from "../model/message";
import ChatFairy from "./ChatFairy";

// F-1 AI 답변 말풍선 하나. 특수 카드(응급/범위 밖)는 답변보다 먼저 보여 줍니다. (와이어프레임 F-1)

interface Props {
  message: AssistantMessage;
  alternate: boolean;
  retryDisabled: boolean;
  visitSaved: boolean;
  onVisit: (messageId: number, text: string) => void;
  emergencyRef?: Ref<HTMLDivElement>;
  onRetry?: () => void;
}

export default function AnswerBubble({ alternate, ...content }: Props) {
  const m = content.message;
  const unavailable = m.outOfScope || m.status === "failed";
  const pose = unavailable ? "sad" : !m.text ? "think" : alternate ? "guide" : "explain";
  return (
    <div className="mb-4 flex items-start gap-2 lg:max-w-[85%]">
      {!m.emergency && <ChatFairy pose={pose} />}
      <AnswerContent {...content} />
    </div>
  );
}

function AnswerContent({ message: m, emergencyRef, onRetry, retryDisabled, visitSaved, onVisit }: Omit<Props, "alternate">) {
  // 답변 글자가 안 오는 건 자해 응급(109)과 범위 밖뿐. 신체 응급(119)은 카드 뒤에 답변이 이어져서 기다리는 표시를 남김(명세 7-6 비고)
  const waiting = m.status === "streaming" && m.emergency?.type !== "self_harm" && !m.outOfScope;
  const { serverId, maskedQuestion } = m;
  const showBubble = m.status !== "failed" && (m.text !== "" || waiting);

  return (
    <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
      {m.emergency && (
        <div
          ref={emergencyRef}
          role="alert"
          className="chat-emergency mb-2 rounded-2xl border-2 border-[#d64545] bg-[#fff5f5] p-4 max-lg:scroll-mb-[calc(var(--limit-height,9rem)+var(--tabs-height,0px))]"
        >
          <p className="font-bold text-[#b42318]">{m.emergency.call}에 바로 연락하세요</p>
          <p className="mt-2 leading-7 whitespace-pre-wrap">{m.emergency.text}</p>
          <a
            href={`tel:${m.emergency.call}`}
            className="tap mt-2 flex items-center justify-center rounded-xl bg-[#d64545] font-bold text-white"
          >
            {m.emergency.call}에 전화하기
          </a>
        </div>
      )}

      {m.outOfScope && (
        <div className="chat-bubble mb-2 bg-whitegold-light p-4 shadow-card">
          <p className="font-bold text-sun-ink">
            {m.outOfScope.type === "unrelated" ? "복약 관련 질문만 답할 수 있어요" : "의사·약사와 상담해 주세요"}
          </p>
          <p className="mt-2 leading-7 whitespace-pre-wrap">{m.outOfScope.text}</p>
          {m.status === "done" && !m.emergency && serverId !== undefined && maskedQuestion?.trim()
            && (m.outOfScope.type === "diagnosis" || m.outOfScope.type === "prescription_change") && (
              visitSaved ? (
                <p role="status" className="mt-4 font-bold text-olive-ink">✓ 진료 준비에 추가됨</p>
              ) : (
                <button
                  type="button"
                  className="tap mt-4 w-full rounded-2xl bg-white px-2 font-bold break-keep text-olive-ink shadow-card hover:bg-leaf-soft"
                  onClick={() => onVisit(serverId, maskedQuestion)}
                >
                  진료 준비에 추가
                </button>
              )
            )}
        </div>
      )}

      {showBubble && (
        <div className={`w-fit max-w-full bg-white px-4 py-3 leading-7 whitespace-pre-wrap shadow-card ${m.emergency ? "rounded-2xl" : "chat-bubble"}`}>
          {m.text || (
            <div role="status">
              <span className="sr-only">답변을 만들고 있어요.</span>
              <span aria-hidden="true" className="chat-dots flex h-6 items-center gap-2">
                {[1, 2, 3].map((dot) => <span key={dot} className="size-2 rounded-full bg-olive" />)}
              </span>
            </div>
          )}
        </div>
      )}

      {/* 답변이 다 나온 뒤에 붙는 정정 안내. 문구는 서버가 보낸 그대로 (명세 7-6 correction) */}
      {showBubble && m.correction && (
        <p className="mt-2 rounded-2xl border-[1.5px] border-whitegold bg-whitegold-light p-4 leading-7 break-keep text-sun-ink" role="alert">
          {m.correction}
        </p>
      )}

      {showBubble && m.sources.length > 0 && (
        <details className="group mt-2">
          <summary className="tap flex w-fit cursor-pointer list-none items-center gap-1 font-semibold text-olive [&::-webkit-details-marker]:hidden">
            <span className="underline underline-offset-4">
              답변 근거 <span className="group-open:hidden">보기</span><span className="hidden group-open:inline">접기</span> ({m.sources.length}건)
            </span>
            <svg aria-hidden="true" viewBox="0 0 16 16" className="size-5 shrink-0 group-open:rotate-180">
              <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </summary>
          <ul className="list-disc space-y-2 border-l-2 border-olive-line pl-6 leading-6 break-keep text-ink-sub">
            {m.sources.map((source, index) => (
              <li key={index}>{source.name}</li>
            ))}
          </ul>
        </details>
      )}

      {m.showProfileLink && (
        <Link to="/my/health" className="tap mt-2 inline-flex items-center font-semibold text-olive underline underline-offset-4">
          건강 프로필을 입력하면 내 상황에 더 맞게 답할 수 있어요
        </Link>
      )}

      {m.status === "failed" && (
        <div className={`w-fit bg-error-soft p-4 text-error shadow-card ${showBubble || m.emergency ? "mt-2 rounded-2xl" : "chat-bubble"}`}>
          <p>{m.errorMessage}</p>
          {/* 이전 대화에서 불러온 실패 답변은 다시 보내기 없음 (명세 7-5-2 비고) */}
          {m.question && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              disabled={retryDisabled}
              className="tap mt-2 rounded-2xl bg-white px-4 font-bold text-olive-ink disabled:opacity-50"
            >
              다시 보내기
            </button>
          )}
        </div>
      )}
    </div>
  );
}
