"""데모 계정으로 둘러보기 (REQ-USER-014, 명세 4장 `POST /auth/demo`, ARCHITECTURE D12). 담당: 설아

원본 회원(`app/jobs/demo_template.py`)과 데모 회원이 같이 쓰는 체험용 값을 둡니다.
"""

from datetime import date
from typing import Any

from app.models.enums import Gender

DEMO_TEMPLATE_KAKAO_ID = "demo_template"

# 체험용 추가 정보. 샘플 처방의 하루날디정(전립선 약) 때문에 남성으로 둡니다.
DEMO_PROFILE: dict[str, Any] = {"name": "김다올", "birth_date": date(1962, 5, 15), "gender": Gender.MALE}
# 생활습관 가이드에 회원 상황 카드(음주)가 나오도록 일주일 2번 마심. 기저질환은 넣지 않습니다.
# 데모 회원은 원본 회원의 가이드를 복사하므로 두 회원의 건강 프로필이 같아야 합니다.
DEMO_HEALTH_PROFILE: dict[str, Any] = {
    "height_cm": 170,
    "weight_kg": 70,
    "is_smoker": False,
    "drinks_per_week": 2,
    "exercise_per_week": 2,
}
