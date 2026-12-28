// F-1 진료 준비 (REQ-CHAT-005·MED-015, 명세 7-E)
import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";

export interface VisitQuestion {
  id: number;
  source: "auto" | "manual" | "button";
  reason_label: string;
  drug_name: string | null;
  chat_message_id: number | null;
  question_text: string;
  target: "hospital" | "pharmacy";
  is_asked: boolean;
  is_resolved: boolean;
  answer_memo: string | null;
}

let mockQuestions: VisitQuestion[] = [
  {
    id: 1,
    source: "auto",
    reason_label: "일과로 복용 조건을 지키기 어려워요",
    drug_name: "가상정",
    chat_message_id: null,
    question_text: "식사 시간이 달라지는 날에는 언제 약을 먹으면 될까요?",
    target: "pharmacy",
    is_asked: false,
    is_resolved: false,
    answer_memo: null,
  },
];
let nextId = 2;

export async function listVisitQuestions(signal?: AbortSignal): Promise<VisitQuestion[]> {
  if (USE_MOCK) return mockQuestions;
  const result = await api<{ questions: VisitQuestion[] }>("/visit-questions", { signal });
  return result.questions;
}

export async function addVisitQuestion(messageId: number, text: string): Promise<VisitQuestion> {
  if (!USE_MOCK) {
    return api<VisitQuestion>("/visit-questions", {
      method: "POST",
      body: { source: "button", chat_message_id: messageId, question_text: text },
    });
  }

  const existing = mockQuestions.find((item) => item.chat_message_id === messageId);
  if (existing) return existing;
  const question: VisitQuestion = {
    id: nextId++,
    source: "button",
    reason_label: "처방 변경·진단 관련 상담 질문이에요",
    drug_name: null,
    chat_message_id: messageId,
    question_text: text,
    target: "hospital",
    is_asked: false,
    is_resolved: false,
    answer_memo: null,
  };
  mockQuestions = [question, ...mockQuestions];
  return question;
}

export async function deleteVisitQuestion(id: number): Promise<void> {
  if (USE_MOCK) {
    mockQuestions = mockQuestions.filter((item) => item.id !== id);
    return;
  }
  return api<void>(`/visit-questions/${id}`, { method: "DELETE" });
}
