"""파트너 미복용 알림 API (명세 7-G, 2차, REQ-NOTI-006). 담당: 설아

- 카카오 추가 동의 저장, 초대 만들기·미리 보기·수락, 연결 조회·끊기. 발송은 워커(`send_partner_alerts()`)가 맡습니다.
- 파트너 쪽 API(수락·조회·끊기)는 추가 정보 입력 전 파트너가 부르므로 `get_logged_in_user`(명세 1-1 예외).
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core import config
from app.dependencies.security import get_logged_in_user, get_request_user
from app.dtos.partner import (
    KakaoConsentRequest,
    PartnerAcceptRequest,
    PartnerAcceptResponse,
    PartnerInvitePreviewResponse,
    PartnerInviteRequest,
    PartnerInviteResponse,
    PartnerLinksResponse,
)
from app.models.users import User
from app.services import partner_service
from app.services.kakao_talk import KakaoTalkClient, get_kakao_talk_client

partner_router = APIRouter(tags=["partners"])


@partner_router.post("/kakao-consents", status_code=status.HTTP_204_NO_CONTENT)
async def save_kakao_consent(
    body: KakaoConsentRequest,
    user: Annotated[User, Depends(get_request_user)],
    kakao: Annotated[KakaoTalkClient, Depends(get_kakao_talk_client)],
) -> None:
    """카카오 추가 동의(talk_message·friends) 뒤 받은 인가 코드로 회원 토큰을 저장합니다."""
    await partner_service.save_kakao_consent(user, body.code, kakao, datetime.now(config.TIMEZONE))


@partner_router.post("/partner-invites", response_model=PartnerInviteResponse, status_code=status.HTTP_201_CREATED)
async def create_partner_invite(
    body: PartnerInviteRequest, user: Annotated[User, Depends(get_request_user)]
) -> PartnerInviteResponse:
    """파트너 초대 링크(24시간)를 만듭니다. '파트너에게 미복용 알림 보내기' 동의를 같이 받습니다."""
    return await partner_service.create_invite(user, body.agree_partner_share, datetime.now(config.TIMEZONE))


@partner_router.get(
    "/partner-invites/{token}", response_model=PartnerInvitePreviewResponse, status_code=status.HTTP_200_OK
)
async def preview_partner_invite(token: str) -> PartnerInvitePreviewResponse:
    """초대 화면에서 누가 초대했는지 봅니다. 인증 없음(파트너는 로그인 전)."""
    return await partner_service.preview_invite(token, datetime.now(config.TIMEZONE))


@partner_router.post(
    "/partner-invites/{token}/accept", response_model=PartnerAcceptResponse, status_code=status.HTTP_200_OK
)
async def accept_partner_invite(
    token: str,
    body: PartnerAcceptRequest,
    user: Annotated[User, Depends(get_logged_in_user)],
    kakao: Annotated[KakaoTalkClient, Depends(get_kakao_talk_client)],
) -> PartnerAcceptResponse:
    """파트너가 초대를 수락해 연결합니다(USER-002 파트너 간단 가입)."""
    return await partner_service.accept_invite(user, token, body, kakao, datetime.now(config.TIMEZONE))


@partner_router.get("/partner-links/me", response_model=PartnerLinksResponse, status_code=status.HTTP_200_OK)
async def get_my_partner_links(user: Annotated[User, Depends(get_logged_in_user)]) -> PartnerLinksResponse:
    """알림 설정 탭(회원 쪽)·파트너 화면(파트너 쪽)의 연결 상태."""
    return await partner_service.get_my_links(user, datetime.now(config.TIMEZONE))


@partner_router.delete("/partner-links/{partner_link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def end_partner_link(partner_link_id: int, user: Annotated[User, Depends(get_logged_in_user)]) -> None:
    """연결을 끊습니다(회원·파트너 모두). 초대 중이면 취소. 남의 연결은 404."""
    await partner_service.end_link(user, partner_link_id, datetime.now(config.TIMEZONE))
