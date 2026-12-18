import type { ChatEvent, ChatSource } from "../api/chat";

// F-1 대화 목록 한 칸(말풍선)의 모양과, SSE 이벤트가 오면 답변 칸을 어떻게 바꿀지 정합니다.

export type Emergency = Extract<ChatEvent, { event: "emergency" }>["data"];
export type OutOfScope = Extract<ChatEvent, { event: "out_of_scope" }>["data"];

export interface Question {
  content: string;
  is_recommended_question: boolean;
}

export interface UserMessage {
  id: number;
  role: "user";
  text: string;
}

export interface AssistantMessage {
  id: number;
  role: "assistant";
  status: "streaming" | "done" | "failed";
  text: string;
  emergency: Emergency | null;
  outOfScope: OutOfScope | null;
  correction: string | null; // 답변 검사에 걸렸을 때 답변 아래에 붙는 정정 안내 문구 (VERI-007)
  sources: ChatSource[];
  showProfileLink: boolean;
  errorMessage: string;
  question: Question; // [다시 보내기] 때 같은 질문을 다시 보내려고 기억해 둠
}

export type ChatMessage = UserMessage | AssistantMessage;

// 이벤트 하나를 받아 답변 칸을 새 값으로 돌려줍니다.
// meta는 답변이 아니라 질문 칸을 바꾸는 이벤트라 화면(ChatPage)에서 처리합니다.
export function applyEvent(m: AssistantMessage, e:ChatEvent): AssistantMessage {
  switch (e.event) {
    case "emergency":
      return { ...m, emergency: e.data };
    case "out_of_scope":
      return { ...m, outOfScope: e.data };
    case "delta":
      return { ...m, text: m.text + e.data.text };
    case "correction":
      return { ...m, correction: e.data.text };
    case "sources":
      return { ...m, sources: e.data.items };
    case "done":
      return { ...m, status: "done", showProfileLink: e.data.show_profile_link };
    case "error":
      return { ...m, status: "failed", errorMessage: e.data.message };
    default:
      return m;
  }
}
