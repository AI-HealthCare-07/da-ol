"""데모 계정으로 둘러보기(REQ-USER-014, 명세 4장 `POST /auth/demo`) 테스트. docker compose의 db가 켜져 있어야 합니다."""

from tortoise.contrib.test import TestCase

from app.models.enums import SignupType
from app.models.users import User


class DemoSignupTypeTest(TestCase):
    async def test_demo_signup_type_is_saved(self):
        user = await User.create(
            kakao_id="demo:signup-type", nickname="체험회원ab12", signup_type=SignupType.DEMO, is_profile_completed=True
        )

        saved = await User.get(id=user.id)

        self.assertEqual(saved.signup_type, SignupType.DEMO)
