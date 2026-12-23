"""파트너 미복용 알림 요청·응답 (명세 7-G, REQ-NOTI-006). 담당: 설아"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import PartnerStatus


class KakaoConsentRequest(BaseModel):
    """카카오 추가 동의 뒤 콜백으로 받은 인가 코드"""

    code: str = Field(min_length=1, max_length=500)


class PartnerInviteRequest(BaseModel):
    """회원의 '파트너에게 미복용 알림 보내기' 동의"""

    agree_partner_share: bool


class PartnerInviteResponse(BaseModel):
    partner_link_id: int
    invite_url: str
    invite_expires_at: datetime


class PartnerInvitePreviewResponse(BaseModel):
    """초대 화면용. 닉네임만 보여 줌(이름·건강 정보 없음)"""

    member_nickname: str
    invite_expires_at: datetime


class PartnerAcceptRequest(BaseModel):
    """파트너 간단 가입 동의 3개 (USER-002)"""

    agree_terms: bool
    agree_privacy: bool
    agree_partner_receive: bool


class PartnerAcceptResponse(BaseModel):
    partner_link_id: int
    member_nickname: str


class PartnerLinkAsMember(BaseModel):
    """회원 쪽 연결. invite_url은 초대 중일 때만, paused_reason은 잠시 꺼졌을 때만"""

    partner_link_id: int
    status: PartnerStatus
    partner_nickname: str | None
    invite_url: str | None
    invite_expires_at: datetime | None
    paused_reason: str | None


class PartnerLinkAsPartner(BaseModel):
    """내가 파트너인 연결. 상태·미복용 통계는 보여 주지 않음(NFR-018)"""

    partner_link_id: int
    member_nickname: str


class PartnerLinksResponse(BaseModel):
    as_member: PartnerLinkAsMember | None
    as_partner: list[PartnerLinkAsPartner]
    kakao_consented: bool
