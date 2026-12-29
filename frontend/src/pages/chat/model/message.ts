import type { ChatEvent, ChatSource, Emergency, HistoryMessage, OutOfScope } from "../api/chat";

// F-1 대화 목록 한 칸(말풍선)의 모양과, SSE 이벤트·이전 대화를 답변 칸으로 어떻게 바꿀지 정합니다.

const HISTORY_FAIL_TEXT = "답변을 불러오지 못했어요"; // 이전 대화의 실패 행 (명세 7-5-2 비고)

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
  serverId?: number;
  maskedQuestion?: string;
  status: "streaming" | "done" | "failed";
  text: string;
  emergency: Emergency | null;
  outOfScope: OutOfScope | null;
  correction: string | null; // 답변 검사에 걸렸을 때 답변 아래에 붙는 정정 안내 문구 (VERI-007)
  sources: ChatSource[];
  showProfileLink: boolean;
  errorMessage: string;
  // [다시 보내기] 때 같은 질문을 다시 보내려고 기억해 둠. 이전 대화에서 불러온 답변은 null(다시 보내기 없음, 명세 7-5-2 비고)
  question: Question | null;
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
      return { ...m, status: "done", serverId: e.data.message_id, showProfileLink: e.data.show_profile_link };
    case "error":
      return { ...m, status: "failed", errorMessage: e.data.message };
    default:
      return m;
  }
}

// 7-5-2 이전 대화 행들을 말풍선으로 바꿉니다. id는 화면에서 새로 붙여 방금 보낸 말풍선 번호와 겹치지 않게 합니다.
// 자해 응급(109)과 범위 밖은 content가 카드 문구와 같아 카드만 보여 줍니다(7-6과 같은 모양).
export function fromHistory(rows: HistoryMessage[], nextId: () => number): ChatMessage[] {
  return rows.map((row, index): ChatMessage => {
    if (row.role === "user") return { id: nextId(), role: "user", text: row.content };
    const previous = rows[index - 1];
    const emergency =
      row.message_type === "emergency_physical" || row.message_type === "emergency_self_harm"
        ? (row.notice as Emergency | null)
        : null;
    const outOfScope =
      row.message_type === "out_of_scope" ? ((row.notice as OutOfScope | null) ?? { type: null, text: row.content }) : null;
    const cardOnly = outOfScope !== null || emergency?.type === "self_harm";
    const failed = row.status === "failed";
    return {
      id: nextId(),
      role: "assistant",
      serverId: row.message_id,
      maskedQuestion: previous?.role === "user" && previous.status === "completed" ? previous.content : undefined,
      status: failed ? "failed" : "done",
      text: failed || cardOnly ? "" : row.content,
      emergency,
      outOfScope,
      correction: row.correction_note,
      sources: [],
      showProfileLink: false,
      errorMessage: failed ? HISTORY_FAIL_TEXT : "",
      question: null,
    };
  });
}
