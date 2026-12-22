import { api } from "./client";
import {
  mockAcceptPartnerInvite,
  mockCreatePartnerInvite,
  mockEndPartnerLink,
  mockGetPartnerLinks,
  mockPreviewPartnerInvite,
  mockSaveKakaoConsent,
} from "./mock";
import type { PartnerAcceptBody, PartnerInvitePreview, PartnerInviteResponse, PartnerLinksResponse } from "./types";
import { USE_MOCK } from "../config/env";

// ---- 7-G 파트너 미복용 알림 (2차, REQ-NOTI-006). E-3 파트너 칸·초대 화면·파트너 화면이 같이 씁니다 ----

// 카카오 추가 동의(talk_message·friends) 뒤 받은 인가 코드. 409 KAKAO_ACCOUNT_MISMATCH·422 KAKAO_SCOPE_MISSING은 message를 보여 줌
export function saveKakaoConsent(code: string): Promise<void> {
  if (USE_MOCK) return mockSaveKakaoConsent();
  return api<void>("/kakao-consents", { method: "POST", body: { code } });
}

// 409 KAKAO_CONSENT_REQUIRED면 카카오 추가 동의부터
export function createPartnerInvite(): Promise<PartnerInviteResponse> {
  if (USE_MOCK) return mockCreatePartnerInvite();
  return api<PartnerInviteResponse>("/partner-invites", { method: "POST", body: { agree_partner_share: true } });
}

// 로그인 전 파트너도 봄(인증 없음). 410 INVITE_EXPIRED
export function previewPartnerInvite(token: string): Promise<PartnerInvitePreview> {
  if (USE_MOCK) return mockPreviewPartnerInvite(token);
  return api<PartnerInvitePreview>(`/partner-invites/${encodeURIComponent(token)}`, { auth: false });
}

export function acceptPartnerInvite(token: string, body: PartnerAcceptBody): Promise<{ partner_link_id: number; member_nickname: string }> {
  if (USE_MOCK) return mockAcceptPartnerInvite();
  return api(`/partner-invites/${encodeURIComponent(token)}/accept`, { method: "POST", body });
}

export function getPartnerLinks(): Promise<PartnerLinksResponse> {
  if (USE_MOCK) return mockGetPartnerLinks();
  return api<PartnerLinksResponse>("/partner-links/me");
}

// 회원·파트너 누구든 끊음. 초대 중이면 취소
export function endPartnerLink(partnerLinkId: number): Promise<void> {
  if (USE_MOCK) return mockEndPartnerLink(partnerLinkId);
  return api<void>(`/partner-links/${partnerLinkId}`, { method: "DELETE" });
}
