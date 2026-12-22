"""파트너 미복용 알림 요청·응답 (명세 7-G, REQ-NOTI-006). 담당: 설아"""

from pydantic import BaseModel, Field


class KakaoConsentRequest(BaseModel):
    """카카오 추가 동의 뒤 콜백으로 받은 인가 코드"""

    code: str = Field(min_length=1, max_length=500)
