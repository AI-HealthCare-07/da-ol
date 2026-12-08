import { useEffect, useState } from "react";
import { createSession, getSuggestions, sendMessage, type Suggestion } from "../api/chat";

// F-1 AI 복약 상담 챗봇 (와이어프레임 F-1. 명세 7-4~6)
// 열 때마다 새 대화방을 만듭니다 (1차는 대화 목록 없음)

export default function ChatPage() {
    const [sessionId, setSessionId] = useState<number | null>(null);
    const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
    const [error, setError] = useState("");
    const [answer, setAnswer] = useStae(""); // 4단계 확인용. 5단계에서 대화 목록으로 변경

    useEffect(() => {
        let ignore
    })
}