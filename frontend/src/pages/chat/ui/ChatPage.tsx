import { useEffect, useState } from "react";
import { createSession, getSuggestions, sendMessage, type Suggestion } from "../api/chat";

// F-1 AI 복약 상담 챗봇 (와이어프레임 F-1. 명세 7-4~6)
// 열 때마다 새 대화방을 만듭니다 (1차는 대화 목록 없음)

export default function ChatPage() {
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [error, setError] = useState("");
  const [answer, setAnswer] = useState(""); // 4단계 확인용. 5단계에서 대화 목록으로 변경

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
        ignore = true
      };
  }, []);

  const ask = async (text: string) => {
    if (sessionId === null) return;
    setAnswer("");
    await sendMessage(sessionId, { content: text, is_recommended_question: true }, (e) => {
      if (e.event === "delta") setAnswer((prev) => prev + e.data.text);
    });
  };

  if (error) return <p className="px-5 pt-6 text-[#c0502a]">{error}</p>
  if (sessionId === null) return <p className="px-5 pt-6 text-ink-sub">상담을 준비하고 있어요...</p>

  return (
    <div className="px-5 pt-2">
      {suggestions.map((s) => (
        <button
          key={s.text}
          className="tap mb-2 block rounded-xl border-[1.5px] border-line bg-white px-4 text-left"
          onClick={() => void ask(s.text)}
        >
          {s.text}
        </button>
      ))}
      <p className="mt-4 whitespace-pre-wrap">{answer}</p>
    </div>
  );
}
