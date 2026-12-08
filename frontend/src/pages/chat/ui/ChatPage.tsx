import { useEffect, useRef, useState, type FormEvent } from "react";
import { createSession, getSuggestions, sendMessage, type Suggestion } from "../api/chat";
import { applyEvent, type AssistantMessage, type ChatMessage, type Question } from "../model/message";

// F-1 AI 복약 상담 챗봇 (와이어프레임 F-1. 명세 7-4~6)
// 열 때마다 새 대화방을 만듭니다 (1차는 대화 목록 없음)

const MAX_LENGTH = 500; // 명세 7-6 content 1~500자
const FAIL_TEXT = "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요";

export default function ChatPage() {
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const nextId = useRef(1);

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

  // 답변이 나오는 중인 말풍선이 하나라도 있으면 새 질문을 막습니다 (명세 7-6 ANSWER_IN_PROGRESS)
  const streaming = messages.some((m) => m.role === "assistant" && m.status === "streaming");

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
        sources: [],
        showProfileLink: false,
        errorMessage: "",
        question,
      },
    ]);

    try {
      await sendMessage(sessionId, question, (e) => {
        if (e.event === "meta") {
          // 서버가 개인정보를 가린 질문으로 내 말풍선을 바꿉니다.
          setMessages((prev) => prev.map((m) => (m.id === userId ? { ...m, text: e.data.masked_content } : m)));
          return;
        }
        updateAnswer(answerId, (m) => applyEvent(m, e));
      });
    } catch {
      /* 아래 줄에서 실패로 바꿉니다 */
    }
    // done이나 error 없이 끝났으면(연결 끊김, 서버 오류 등) 실패로 봅니다.
    updateAnswer(answerId, (m) => (m.status === "streaming" ? { ...m, status: "failed", errorMessage: FAIL_TEXT } : m));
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
            <div
              key={m.id}
              className="mb-3 w-fit max-w-[85%] rounded-2xl rounded-bl-sm bg-white px-4 py-2 whitespace-pre-wrap shadow-sm"
            >
              {m.text || (m.status === "streaming" ? "답변을 만들고 있어요..." : "")}
            </div>
          ),
        )}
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
          {input.length}/{MAX_LENGTH}
        </p>
      </form>
    </>
  );
}
