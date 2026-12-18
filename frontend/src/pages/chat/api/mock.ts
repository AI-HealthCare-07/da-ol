import type { ChatEvent, SessionResponse, SuggestionResponse } from "./chat";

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

type MockCase = "normal" | "physical" | "self_harm" | "out_of_scope" | "correction" | "error";
type MiddleEvent = Exclude<ChatEvent, { event: "meta" } | { event: "done" }>;

const SUGGESTIONS: SuggestionResponse = {
  questions: [
    { text: "가상정 먹고 술 마셔도 되나요?", drug_name: "가상정" },
    { text: "가상캡슐은 식전에 먹어도 되나요?", drug_name: "가상캡슐" },
    { text: "함께 피해야 할 음식이 있나요?", drug_name: null },
  ],
};

const SESSION: SessionResponse = { session_id: 77, created_at: "2026-11-20T10:00:00+09:00" };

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
  return Promise.resolve({ ...SESSION });
}

// 7-6 흉내: meta → 상황별 이벤트(0.3초 간격) → done(error 상황이면 done 없음)
export async function mockSendMessage(
  content: string,
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const mockCase = pickCase(content);
  const userMessageId = nextMessageId++;
  onEvent({ event: "meta", data: { user_message_id: userMessageId, masked_content: content } });
  for (const e of EVENTS[mockCase]) {
    await wait(signal);
    onEvent(structuredClone(e));
  }
  if (mockCase !== "error") {
    onEvent({ event: "done", data: { message_id: nextMessageId++, show_profile_link: false } });
  }
}
