"""파트너 미복용 알림 요청·응답 (명세 7-G, REQ-NOTI-006). 담당: 설아"""

from datetime import datetime

from pydantic import BaseModel, Field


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
