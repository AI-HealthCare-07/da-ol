"""파트너 미복용 알림 API (명세 7-G, 2차, REQ-NOTI-006). 담당: 설아

- 카카오 추가 동의 저장. 초대·수락·끊기는 구역 2에서 더합니다.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.core import config
from app.dependencies.security import get_request_user
from app.dtos.partner import KakaoConsentRequest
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
