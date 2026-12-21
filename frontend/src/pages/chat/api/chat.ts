import { api, apiStream } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import {
  mockCreateSession,
  mockDeleteSession,
  mockGetSessionMessages,
  mockGetSuggestions,
  mockListSessions,
  mockSendMessage,
} from "./mock";

// 명세 7장 챗봇 API, F-1에서만 사용

export interface Suggestion {
  text: string;
  drug_name: string | null;
}

export interface SuggestionResponse {
  questions: Suggestion[];
}

export interface SessionResponse {
  session_id: number;
  created_at: string;
}

// 7-4
export function getSuggestions(): Promise<SuggestionResponse> {
  if (USE_MOCK) return mockGetSuggestions();
  return api<SuggestionResponse>("/chat/suggestions");
}

// 7-5
export function createSession(): Promise<SessionResponse> {
  if (USE_MOCK) return mockCreateSession();
  return api<SessionResponse>("/chat/sessions", { method: "POST" });
}

export interface SessionSummary {
  session_id: number;
  title: string;
  updated_at: string;
}

export interface SessionListResponse {
  items: SessionSummary[];
  page: number;
  size: number;
  total: number;
}

export type Emergency = Extract<ChatEvent, { event: "emergency" }>["data"];
// 이전 대화에서는 저장된 문구로 종류를 찾고, 문구가 바뀌어 못 찾으면 type이 null (명세 7-5-2 비고)
export type OutOfScope = Omit<Extract<ChatEvent, { event: "out_of_scope" }>["data"], "type"> & {
  type: Extract<ChatEvent, { event: "out_of_scope" }>["data"]["type"] | null;
};

export interface HistoryMessage {
  message_id: number;
  role: "user" | "assistant";
  message_type: "normal" | "emergency_physical" | "emergency_self_harm" | "out_of_scope";
  status: "completed" | "failed";
  content: string;
  notice: Emergency | OutOfScope | null;
  correction_note: string | null;
  created_at: string;
}

export interface SessionMessagesResponse {
  session_id: number;
  title: string;
  messages: HistoryMessage[];
}

export const SESSION_PAGE_SIZE = 20;

// 7-5-1 이전 대화 목록 (2차 CHAT-003)
export function listSessions(page: number): Promise<SessionListResponse> {
  if (USE_MOCK) return mockListSessions(page, SESSION_PAGE_SIZE);
  return api<SessionListResponse>(`/chat/sessions?page=${page}&size=${SESSION_PAGE_SIZE}`);
}

// 7-5-2 이전 대화 내용
export function getSessionMessages(sessionId: number): Promise<SessionMessagesResponse> {
  if (USE_MOCK) return mockGetSessionMessages(sessionId);
  return api<SessionMessagesResponse>(`/chat/sessions/${sessionId}/messages`);
}

// 7-5-3 대화 지우기 (204)
export function deleteSession(sessionId: number): Promise<void> {
  if (USE_MOCK) return mockDeleteSession(sessionId);
  return api<void>(`/chat/sessions/${sessionId}`, { method: "DELETE" });
}

export type ChatSource = { drug_id: number; name: string } | { rag_document_id: number; name: string };

// 7-6 SSE 이벤트
export type ChatEvent =
  | { event: "meta"; data: { user_message_id: number; masked_content: string } }
  | { event: "emergency"; data: { type: "physical" | "self_harm"; call: "119" | "109"; text: string } }
  | { event: "out_of_scope"; data: { type: "diagnosis" | "prescription_change" | "unrelated"; text: string } }
  | { event: "delta"; data: { text: string } }
  | { event: "correction"; data: { types: ("forbidden" | "unknown_drug")[]; text: string } }
  | { event: "sources"; data: { items: ChatSource[] } }
  | { event: "done"; data: { message_id: number; show_profile_link: boolean } }
  | { event: "error"; data: { code: string; message: string } }

// 7-6 질문 보내기. 이벤트가 하나 완성될 때마다 onEvent를 부르고, 스트림이 끝나면 함수도 끝납니다.
// signal로 중간에 끊을 수 있습니다(화면을 나가면 끊어서 서버도 LLM 호출을 멈춤, 명세 7-6 비고)
export async function sendMessage(
  sessionId: number,
  body: { content: string; is_recommended_question: boolean },
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (USE_MOCK) return mockSendMessage(sessionId, body.content, onEvent, signal);
  const res = await apiStream(`/chat/sessions/${sessionId}/messages`, { method: "POST", body, signal });
  if (!res.body) throw new Error("응답 본문이 없어요.");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    buffer = buffer.replace(/\r\n/g, "\n");  // 서버에 따라 줄바꿈이 \r\n으로 올 수 있음

    let end = buffer.indexOf("\n\n");
    while (end !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const parsed = parseBlock(block);
      if (parsed) onEvent(parsed);
      end = buffer.indexOf("\n\n");
    }
  }

  // 빈 줄 없이 끝났으면 남은 마지막 덩어리도 처리합니다
  buffer += decoder.decode();
  const last = parseBlock(buffer.replace(/\r\n/g, "\n").trim());
  if (last) onEvent(last);
}

// "event: 이름\ndata: JSON" 한 덩어리를 ChatEvent로 바꿉니다.
function parseBlock(block: string): ChatEvent | null {
  let event = "";
  let data = "";
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!event || !data) return null;
  return { event, data: JSON.parse(data) } as ChatEvent;
}
