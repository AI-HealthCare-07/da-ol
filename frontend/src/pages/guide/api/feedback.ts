import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";

// 명세 7-B 만족도 평가 (2차, REQ-GUIDE-008). D-2에서 가이드마다 '도움됨 / 아쉬움'을 남깁니다.
// 챗봇 답변 평가(/chat/messages/{id}/feedback)는 실제 챗봇이 연결된 뒤 F-1에서 붙입니다.

export type FeedbackRating = "helpful" | "not_helpful";
export type FeedbackReason = "hard_terms" | "lack_info" | "inaccurate" | "etc";

export interface FeedbackRequest {
  rating: FeedbackRating;
  reason: FeedbackReason | null; // not_helpful일 때만
  reason_text: string | null; // reason = etc일 때만, 100자
}

export interface FeedbackResponse {
  rating: FeedbackRating | null; // 아직 평가가 없으면 네 칸 모두 null
  reason: FeedbackReason | null;
  reason_text: string | null;
  updated_at: string | null;
}

export const REASON_TEXT_MAX = 100;

export const REASON_LABELS: Record<FeedbackReason, string> = {
  hard_terms: "용어가 어려워요",
  lack_info: "정보가 부족해요",
  inaccurate: "정확하지 않아요",
  etc: "기타",
};

// ---- 목 (VITE_USE_MOCK=true) ----
const mockStore = new Map<number, FeedbackResponse>();
const EMPTY: FeedbackResponse = { rating: null, reason: null, reason_text: null, updated_at: null };

export function getGuideFeedback(guideId: number): Promise<FeedbackResponse> {
  if (USE_MOCK) return Promise.resolve(mockStore.get(guideId) ?? EMPTY);
  return api<FeedbackResponse>(`/guides/${guideId}/feedback`);
}

export function putGuideFeedback(guideId: number, body: FeedbackRequest): Promise<FeedbackResponse> {
  if (USE_MOCK) {
    const saved = { ...body, updated_at: new Date().toISOString() };
    mockStore.set(guideId, saved);
    return Promise.resolve(saved);
  }
  return api<FeedbackResponse>(`/guides/${guideId}/feedback`, { method: "PUT", body });
}
