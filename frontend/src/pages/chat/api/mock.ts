import { ApiError } from "@/shared/api/client";
import type {
  ChatEvent,
  HistoryMessage,
  SessionListResponse,
  SessionMessagesResponse,
  SessionResponse,
  SuggestionResponse,
} from "./chat";

// VITE_USE_MOCK=true일 때 쓰는 챗봇 가짜 응답. 약 이름은 모두 가상입니다.
// 문장은 백엔드 가짜 API 예시(app/apis/v1/examples/guide_chat_examples.py)에서 옮겼고, 정정 안내 문구는 명세 7-6과 같습니다.
// 이벤트 순서와 간격(0.3초)은 가짜 라우터(app/apis/v1/chat_routers.py)를 따릅니다.
//
// 질문에 아래 낱말이 있으면 그 상황의 카드를 볼 수 있어요(없으면 일반 답변).
// - "가슴" 또는 "119" → 신체 응급(119) 카드 뒤에 답변
// - "109" 또는 "힘들" → 자해 응급(109) 카드만
// - "진단" → 범위 밖 카드만
// - "정정" → 답변 뒤에 정정 안내
// - "오류" → 답변 도중 실패, [다시 보내기]
//
// 이전 대화(7-5-1~3)는 아래 메모리 저장소에 둡니다. 견본 대화 2개가 있고, 가짜 모드에서 보낸 질문도 쌓입니다(새로고침하면 처음으로).

type MockCase = "normal" | "physical" | "self_harm" | "out_of_scope" | "correction" | "error";
type MiddleEvent = Exclude<ChatEvent, { event: "meta" } | { event: "done" }>;

const SUGGESTIONS: SuggestionResponse = {
  questions: [
    { text: "가상정 먹고 술 마셔도 되나요?", drug_name: "가상정" },
    { text: "가상캡슐은 식전에 먹어도 되나요?", drug_name: "가상캡슐" },
    { text: "함께 피해야 할 음식이 있나요?", drug_name: null },
  ],
};


// 상황별 가운데 이벤트 (meta와 done은 mockSendMessage가 붙임)
const EVENTS: Record<MockCase, MiddleEvent[]> = {
  normal: [
    { event: "delta", data: { text: "가상진통정은 " } },
    { event: "delta", data: { text: "지금 드시는 약과 함께 드셔도 되는지 " } },
    { event: "delta", data: { text: "의사·약사에게 확인해 주세요." } },
    { event: "sources", data: { items: [{ drug_id: 1204, name: "의약품개요정보(e약은요): 가상정" }] } },
  ],
  physical: [
    { event: "emergency", data: { type: "physical", call: "119", text: "가슴 통증이 심하면 바로 119에 전화하세요." } },
    { event: "delta", data: { text: "약과 관련해서는 " } },
    { event: "delta", data: { text: "응급 처치를 받은 뒤 의사에게 복용 중인 약을 알려 주세요." } },
    { event: "sources", data: { items: [] } },
  ],
  self_harm: [
    {
      event: "emergency",
      data: { type: "self_harm", call: "109", text: "혼자 힘들어하지 마세요. 109에 전화하면 바로 이야기를 들어 드려요." },
    },
  ],
  out_of_scope: [
    { event: "out_of_scope", data: { type: "diagnosis", text: "진단은 의사만 할 수 있어요. 진료 때 의사에게 물어봐 주세요." } },
  ],
  correction: [
    { event: "delta", data: { text: "홍삼을 가상정과 함께 드셔도 되는지 " } },
    { event: "delta", data: { text: "의사·약사에게 확인해 주세요." } },
    {
      event: "correction",
      data: {
        types: ["unknown_drug"],
        text: "이 답변에는 처방과 다른 내용이 있을 수 있어요. 약을 바꾸거나 끊기 전에 의사·약사와 상의하세요.",
      },
    },
    { event: "sources", data: { items: [{ drug_id: 1204, name: "의약품개요정보(e약은요): 가상정" }] } },
  ],
  error: [
    { event: "delta", data: { text: "가상진통정은 " } },
    { event: "error", data: { code: "EXTERNAL_API_ERROR", message: "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요" } },
  ],
};

interface MockSession {
  id: number;
  title: string | null; // 첫 질문 전에는 비어 있어 목록에 안 나옴 (명세 7-5-1 비고)
  updated_at: string;
  deleted: boolean;
  messages: HistoryMessage[];
}

const NOT_FOUND = () => new ApiError(404, { code: "NOT_FOUND", message: "대화방을 찾을 수 없어요" });

// 지금 시각을 서버처럼 "+09:00" 붙은 KST 문자열로
function nowKST(): string {
  return new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 19) + "+09:00";
}

// 상황별 이벤트에서 이전 대화 행 하나를 만듭니다(7-6에서 저장되는 모양과 같게)
function historyAnswer(id: number, mockCase: MockCase, createdAt: string): HistoryMessage {
  const events = EVENTS[mockCase];
  const emergency = events.find((e) => e.event === "emergency");
  const outOfScope = events.find((e) => e.event === "out_of_scope");
  const correction = events.find((e) => e.event === "correction");
  const failed = events.some((e) => e.event === "error");
  const text = events.map((e) => (e.event === "delta" ? e.data.text : "")).join("");
  let messageType: HistoryMessage["message_type"] = "normal";
  let notice: HistoryMessage["notice"] = null;
  let content = text;
  if (emergency) {
    messageType = emergency.data.type === "physical" ? "emergency_physical" : "emergency_self_harm";
    notice = emergency.data;
    if (emergency.data.type === "self_harm") content = emergency.data.text;
  } else if (outOfScope) {
    messageType = "out_of_scope";
    notice = outOfScope.data;
    content = outOfScope.data.text;
  }
  return {
    message_id: id,
    role: "assistant",
    message_type: messageType,
    status: failed ? "failed" : "completed",
    content: failed ? "" : content,
    notice,
    correction_note: correction ? correction.data.text : null,
    created_at: createdAt,
  };
}

function historyQuestion(id: number, content: string, createdAt: string): HistoryMessage {
  return {
    message_id: id,
    role: "user",
    message_type: "normal",
    status: "completed",
    content,
    notice: null,
    correction_note: null,
    created_at: createdAt,
  };
}

// 견본 대화 2개: 응급 카드·일반 답변 / 정정 안내·실패한 답변
const sessions: MockSession[] = [
  {
    id: 75,
    title: "가슴이 답답한데 가상정 계속",
    updated_at: "2026-12-16T21:10:00+09:00",
    deleted: false,
    messages: [
      historyQuestion(701, "가슴이 답답한데 가상정 계속 먹어도 되나요?", "2026-12-16T21:05:00+09:00"),
      historyAnswer(702, "physical", "2026-12-16T21:05:01+09:00"),
      historyQuestion(703, "가상정 먹고 술 마셔도 되나요?", "2026-12-16T21:10:00+09:00"),
      historyAnswer(704, "normal", "2026-12-16T21:10:01+09:00"),
    ],
  },
  {
    id: 76,
    title: "홍삼이랑 가상정 같이 먹어도 되나",
    updated_at: "2026-12-17T10:07:00+09:00",
    deleted: false,
    messages: [
      historyQuestion(705, "홍삼이랑 가상정 같이 먹어도 되나요? 정정", "2026-12-17T10:05:00+09:00"),
      historyAnswer(706, "correction", "2026-12-17T10:05:01+09:00"),
      historyQuestion(707, "가상캡슐은 식전에 먹어도 되나요? 오류", "2026-12-17T10:07:00+09:00"),
      historyAnswer(708, "error", "2026-12-17T10:07:01+09:00"),
    ],
  },
];

let nextSessionId = 77;

function ownSession(sessionId: number): MockSession {
  const session = sessions.find((x) => x.id === sessionId && !x.deleted);
  if (!session) throw NOT_FOUND();
  return session;
}

let nextMessageId = 811;

function pickCase(content: string): MockCase {
  if (content.includes("가슴") || content.includes("119")) return "physical";
  if (content.includes("109") || content.includes("힘들")) return "self_harm";
  if (content.includes("진단")) return "out_of_scope";
  if (content.includes("정정")) return "correction";
  if (content.includes("오류")) return "error";
  return "normal";
}

// 0.3초 기다립니다. 화면을 나가서 끊기면 바로 멈춥니다(실제 fetch가 끊길 때처럼 AbortError).
function wait(signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, 300);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

// 7-4
export function mockGetSuggestions(): Promise<SuggestionResponse> {
  return Promise.resolve(structuredClone(SUGGESTIONS));
}

// 7-5
export function mockCreateSession(): Promise<SessionResponse> {
  const createdAt = nowKST();
  const session: MockSession = { id: nextSessionId++, title: null, updated_at: createdAt, deleted: false, messages: [] };
  sessions.push(session);
  return Promise.resolve({ session_id: session.id, created_at: createdAt });
}

// 7-5-1: 제목 있는 대화방만 마지막 질문 최신순(같으면 번호 큰 순)
export function mockListSessions(page: number, size: number): Promise<SessionListResponse> {
  const visible = sessions
    .filter((x) => !x.deleted && x.title !== null)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at) || b.id - a.id);
  const items = visible
    .slice((page - 1) * size, page * size)
    .map((x) => ({ session_id: x.id, title: x.title ?? "", updated_at: x.updated_at }));
  return Promise.resolve({ items, page, size, total: visible.length });
}

// 7-5-2
export async function mockGetSessionMessages(sessionId: number): Promise<SessionMessagesResponse> {
  const session = ownSession(sessionId);
  return { session_id: session.id, title: session.title ?? "", messages: structuredClone(session.messages) };
}

// 7-5-3
export async function mockDeleteSession(sessionId: number): Promise<void> {
  ownSession(sessionId).deleted = true;
}

// 7-6 흉내: meta → 상황별 이벤트(0.3초 간격) → done(error 상황이면 done 없음)
// 보낸 질문과 답변은 대화방에 쌓여 이전 대화 목록에서 다시 볼 수 있습니다.
export async function mockSendMessage(
  sessionId: number,
  content: string,
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const session = ownSession(sessionId); // 지운 대화방이면 스트림을 열기 전에 404 (명세 7-6 에러)
  const mockCase = pickCase(content);
  const userMessageId = nextMessageId++;
  const askedAt = nowKST();
  // 제목은 첫 질문의 줄바꿈·연속 공백을 한 칸으로 줄인 앞 20자 (명세 7-5 비고)
  session.title ??= content.replace(/\s+/g, " ").trim().slice(0, 20);
  session.updated_at = askedAt;
  session.messages.push(historyQuestion(userMessageId, content, askedAt));
  onEvent({ event: "meta", data: { user_message_id: userMessageId, masked_content: content } });
  const answerId = nextMessageId++;
  try {
    for (const e of EVENTS[mockCase]) {
      await wait(signal);
      onEvent(structuredClone(e));
    }
  } finally {
    // 끊기거나 실패해도 답변 행은 남습니다(서버는 failed로 저장)
    const answer = historyAnswer(answerId, mockCase, nowKST());
    if (signal?.aborted) Object.assign(answer, { status: "failed", content: "" });
    session.messages.push(answer);
  }
  if (mockCase !== "error") {
    onEvent({ event: "done", data: { message_id: answerId, show_profile_link: false } });
  }
}
