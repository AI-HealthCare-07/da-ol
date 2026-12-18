import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/shared/api/client";
import { createSession, getSuggestions, sendMessage, type Suggestion } from "../api/chat";
import { applyEvent, type AssistantMessage, type ChatMessage, type Question } from "../model/message";
import AnswerBubble from "./AnswerBubble";

// F-1 AI 복약 상담 챗봇 (와이어프레임 F-1. 명세 7-4~6)
// 열 때마다 새 대화방을 만듭니다 (1차는 대화 목록 없음)

const MAX_LENGTH = 500; // 명세 7-6 content 1~500자
const FAIL_TEXT = "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요";
const DISCLAIMER = "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다."; // 가이드와 같은 고정 문구

export default function ChatPage() {
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const nextId = useRef(1);
  const bottomRef = useRef<HTMLDivElement>(null); // 목록 맨 아래 표시
  const abortRef = useRef<AbortController | null>(null); // 지금 열린 스트림을 끊는 스위치

  // 답변이 나오는 중인 말풍선이 하나라도 있으면 새 질문을 막습니다 (명세 7-6 ANSWER_IN_PROGRESS)
  const streaming = messages.some((m) => m.role === "assistant" && m.status === "streaming");

  // 말풍선이 생기거나 글자가 붙을 때마다 맨 아래로
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: streaming ? "auto" : "smooth", block: "end" });
  }, [messages, streaming]);

  // 화면을 나가면 열린 스트림을 끊습니다(서버도 LLM 호출을 멈춤, 명세 7-6 비고)
  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    let ignore = false;
    Promise.all([createSession(), getSuggestions()])
      .then(([session, sug]) => {
        if (ignore) return;
        setSessionId(session.session_id);
        setSuggestions(sug.questions);
      })
      .catch(() => {
        if (!ignore) setError("상담을 시작하지 못했어요. 다시 시도해 주세요.");
      });
    return () => {
      ignore = true;
    };
  }, []);

  // id번 답변 칸만 change로 바꾸고 나머지는 그대로 둡니다.
  const updateAnswer = (id: number, change: (m: AssistantMessage) => AssistantMessage) => {
    setMessages((prev) => prev.map((m) => (m.id === id && m.role === "assistant" ? change(m) : m)));
  };

  const ask = async (question: Question) => {
    if (sessionId === null || streaming) return;
    const userId = nextId.current++;
    const answerId = nextId.current++;
    setMessages((prev) => [
      ...prev,
      { id: userId, role: "user", text: question.content },
      {
        id: answerId,
        role: "assistant",
        status: "streaming",
        text: "",
        emergency: null,
        outOfScope: null,
        correction: null,
        sources: [],
        showProfileLink: false,
        errorMessage: "",
        question,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    let failText = FAIL_TEXT;

    try {
      await sendMessage(
        sessionId,
        question,
        (e) => {
          if (e.event === "meta") {
            // 서버가 개인정보를 가린 질문으로 내 말풍선을 바꿉니다
            setMessages((prev) => prev.map((m) => (m.id === userId ? { ...m, text: e.data.masked_content } : m)));
            return;
          }
          updateAnswer(answerId, (m) => applyEvent(m, e));
        },
        controller.signal,
      );
    } catch (err) {
      if (controller.signal.aborted) return; // 화면을 나가서 끊은 것
      controller.abort(); // 스트림 도중 오류(JSON 해석 실패 등)면 연결을 닫아 서버도 생성을 멈추게(명세 7-6 비고, 비용)
      if (err instanceof ApiError && err.code === "NOT_FOUND") {
        // 대화방이 없어졌으면 새로 만들고, 다시 보내기로 이어 가게 합니다 (명세 7-6 에러)
        try {
          setSessionId((await createSession()).session_id);
        } catch {
          /* 다시 보내기 때 또 실패하면 같은 안내가 나옴 */
        }
        failText = "대화가 끊겨 새로 시작했어요. 다시 보내기를 눌러 주세요.";
      } else if (err instanceof ApiError && err.code === "ANSWER_IN_PROGRESS") {
        failText = "앞 질문의 답변이 아직 나오고 있어요. 잠시 후 다시 보내 주세요.";
      } else if (err instanceof ApiError && err.code === "VALIDATION_ERROR") {
        failText = "질문은 500자까지 입력할 수 있어요.";
      } else if (err instanceof ApiError && (err.code === "RATE_LIMITED" || err.code === "DEMO_CLOSED")) {
        // 하루 한도(일반 50회·데모 10회)·데모 전체 마감(USER-014): 서버 문구 그대로 (명세 7-6 에러)
        failText = err.message;
      }
    }
    // done이나 error 없이 끝났으면(연결 끊김, 서버 오류 등) 실패로 봅니다
    updateAnswer(answerId, (m) => (m.status === "streaming" ? { ...m, status: "failed", errorMessage: failText } : m));
  };

  const retry = (answer: AssistantMessage) => {
    setMessages((prev) => prev.filter((x, i) => x.id !== answer.id && prev[i + 1]?.id !== answer.id));
    void ask(answer.question);
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const content = input.trim();
    if (!content) return;
    setInput("");
    void ask({ content, is_recommended_question: false });
  };

  if (error) return <p className="px-5 pt-6 text-[#c0502a]">{error}</p>;
  if (sessionId === null) return <p className="px-5 pt-6 text-ink-sub">상담을 준비하고 있어요...</p>;

  return (
    <>
      <div className="px-5 pt-2 pb-36">
        <p className="mb-4 rounded-xl bg-whitegold-light px-4 py-3 text-[15px] text-ink-sub">{DISCLAIMER}</p>
        {messages.length === 0 && (
          <>
            <p className="mb-3 text-ink-sub">복용 중인 약에 대해 궁금한 걸 물어보세요.</p>
            {suggestions.map((s) => (
              <button
                key={s.text}
                className="tap mb-2 block rounded-xl border-[1.5px] border-line bg-white px-4 text-left"
                onClick={() => void ask({ content: s.text, is_recommended_question: true })}
              >
                {s.text}
              </button>
            ))}
          </>
        )}

        {messages.map((m) =>
          m.role === "user" ? (
            <p
              key={m.id}
              className="mb-3 ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-sm bg-leaf px-4 py-2 whitespace-pre-wrap text-white"
            >
              {m.text}
            </p>
          ) : (
            <AnswerBubble key={m.id} message={m} onRetry={() => retry(m)} />
          ),
        )}
        <div ref={bottomRef} className="scroll-mb-40" />
      </div>

      <form
        onSubmit={onSubmit}
        className="fixed bottom-0 left-1/2 w-full max-w-[480px] -translate-x-1/2 border-t border-line bg-cream px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))]"
      >
        <div className="flex gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={MAX_LENGTH}
            rows={2}
            placeholder="궁금한 걸 물어보세요"
            aria-label="질문 입력"
            className="flex-1 resize-none rounded-xl border-[1.5px] border-line bg-white px-3 py-2 text-[16px]"
          />
          <button
            type="submit"
            disabled={!input.trim() || streaming}
            className="tap rounded-xl bg-leaf px-4 font-bold text-white disabled:opacity-40"
          >
            전송
          </button>
        </div>
        <p className="mt-1 text-right text-[14px] text-ink-sub">
          {streaming ? "답변이 끝나면 보낼 수 있어요" : `${input.length}/${MAX_LENGTH}`}
        </p>
      </form>
    </>
  );
}
