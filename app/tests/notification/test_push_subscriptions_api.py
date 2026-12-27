"""웹 푸시 구독 API (명세 7-G, REQ-NOTI-002) 테스트. 테스트 DB를 사용합니다.

POST·DELETE /push-subscriptions. 같은 기기(endpoint)는 한 행이라 다른 회원이 켜면 그 행을 바꿉니다.
"""

from typing import Any
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.notifications import PushSubscription
from app.models.users import User

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc"


def subscription_body(endpoint: str = ENDPOINT, p256dh: str = "p-key", auth: str = "a-key") -> dict[str, Any]:
    """브라우저 PushSubscription.toJSON() 모양"""
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


class PushSubscriptionsApiTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="9101", nickname="푸시회원a1", is_profile_completed=True)
        self.other = await User.create(kakao_id="9102", nickname="다른회원b2", is_profile_completed=True)

    async def call(self, method: str, path: str, body: dict | None = None, user: User | None = None):
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(
                method, f"/api/v1{path}", json=body, headers={"Authorization": f"Bearer {token}"}
            )

    async def test_post_new_endpoint_saves_and_returns_201(self) -> None:
        response = await self.call("POST", "/push-subscriptions", subscription_body())

        assert response.status_code == status.HTTP_201_CREATED
        row = await PushSubscription.get(endpoint=ENDPOINT)
        assert (row.user_id, row.p256dh, row.auth) == (self.user.id, "p-key", "a-key")
        body = response.json()
        assert body["push_subscription_id"] == row.id
        assert body["created_at"].endswith("+09:00")  # KST

    async def test_post_same_endpoint_updates_owner_and_keys_and_returns_200(self) -> None:
        # 같은 기기에서 다른 회원이 로그인해 켠 경우: 새 행이 아니라 그 행의 회원·키를 바꿈
        first = await self.call("POST", "/push-subscriptions", subscription_body())

        response = await self.call(
            "POST", "/push-subscriptions", subscription_body(p256dh="new-p", auth="new-a"), self.other
        )

        assert response.status_code == status.HTTP_200_OK
        assert await PushSubscription.filter(endpoint=ENDPOINT).count() == 1
        row = await PushSubscription.get(endpoint=ENDPOINT)
        assert (row.user_id, row.p256dh, row.auth) == (self.other.id, "new-p", "new-a")
        assert response.json()["push_subscription_id"] == first.json()["push_subscription_id"]

    async def test_post_same_new_endpoint_at_once_updates_row_instead_of_500(self) -> None:
        # 같은 회원이 두 번 눌러 두 요청이 모두 '없음'을 본 뒤 만들려는 경우: 늦은 쪽이 unique에 걸려도 그 행을 바꿈
        first = await self.call("POST", "/push-subscriptions", subscription_body())
        real_get_or_none = PushSubscription.get_or_none

        async def miss_once(*args, **kwargs):
            if kwargs.get("endpoint") == ENDPOINT and not hasattr(miss_once, "missed"):
                miss_once.missed = True
                return None
            return await real_get_or_none(*args, **kwargs)

        with patch.object(PushSubscription, "get_or_none", miss_once):
            response = await self.call("POST", "/push-subscriptions", subscription_body(p256dh="new-p", auth="new-a"))

        assert response.status_code == status.HTTP_200_OK
        assert response.json()["push_subscription_id"] == first.json()["push_subscription_id"]
        row = await PushSubscription.get(endpoint=ENDPOINT)
        assert (row.user_id, row.p256dh, row.auth) == (self.user.id, "new-p", "new-a")
        assert await PushSubscription.all().count() == 1

    async def test_post_invalid_body_returns_422_and_saves_nothing(self) -> None:
        bad_bodies = {
            "endpoint": subscription_body(endpoint="http://fcm.googleapis.com/fcm/send/abc"),  # https 아님
            "endpoint ": subscription_body(endpoint="https://example.com/" + "a" * 481),  # 501자
            "keys": {"endpoint": ENDPOINT},  # keys 없음
            "keys.p256dh": {"endpoint": ENDPOINT, "keys": {"auth": "a-key"}},
            "keys.auth": {"endpoint": ENDPOINT, "keys": {"p256dh": "p-key"}},
            "keys.p256dh ": subscription_body(p256dh=""),  # 빈 값
            "keys.auth ": subscription_body(auth=""),
        }

        for field, body in bad_bodies.items():
            response = await self.call("POST", "/push-subscriptions", body)

            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, field
            assert response.json()["code"] == "VALIDATION_ERROR"
            assert field.strip() in response.json()["fields"], field
        assert await PushSubscription.all().count() == 0

    async def test_post_accepts_browser_push_hosts(self) -> None:
        # 크롬·삼성 인터넷(FCM), 사파리·아이폰 홈 화면 앱(애플), 파이어폭스, 엣지(WNS)
        endpoints = [
            "https://fcm.googleapis.com/fcm/send/abc",
            "https://web.push.apple.com/QGm1",
            "https://updates.push.services.mozilla.com/wpush/v2/gAAA",
            "https://wns2-bl2p.notify.windows.com/w/?token=BQYA",
        ]

        for endpoint in endpoints:
            response = await self.call("POST", "/push-subscriptions", subscription_body(endpoint=endpoint))

            assert response.status_code == status.HTTP_201_CREATED, endpoint
        assert await PushSubscription.all().count() == len(endpoints)

    async def test_post_rejects_hosts_outside_push_services(self) -> None:
        # 서버가 이 주소로 요청을 보내므로 내부망·다른 서버를 부르게 할 수 없게 막음(SSRF)
        endpoints = [
            "https://169.254.169.254/latest/meta-data",  # 클라우드 메타데이터
            "https://localhost/fcm/send/abc",
            "https://example.com/fcm.googleapis.com/fcm/send/abc",  # 경로에만 들어 있음
            "https://fcm.googleapis.com.example.com/fcm/send/abc",  # 뒤에 다른 도메인
            "https://evilnotify.windows.com/w/",  # 점 없이 끝만 같음
            "https://fcm.googleapis.com:8443/fcm/send/abc",  # 다른 포트
            "https://user@fcm.googleapis.com/fcm/send/abc",  # 사용자 정보
            "https://evil.com\\.push.apple.com/QGm1",  # 백슬래시로 끝만 맞춤
            "https://evil.com%2f.push.apple.com/QGm1",  # 인코딩한 슬래시
            "https://.push.apple.com/QGm1",  # 빈 하위 이름
            "https://a..notify.windows.com/w/",  # 빈 칸이 낀 이름
        ]

        for endpoint in endpoints:
            response = await self.call("POST", "/push-subscriptions", subscription_body(endpoint=endpoint))

            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT, endpoint
            assert "endpoint" in response.json()["fields"], endpoint
        assert await PushSubscription.all().count() == 0

    async def test_delete_removes_only_my_subscription(self) -> None:
        mine = "https://fcm.googleapis.com/fcm/send/mine"
        await PushSubscription.create(user=self.user, endpoint=mine, p256dh="p", auth="a")
        await PushSubscription.create(user=self.user, endpoint=ENDPOINT, p256dh="p", auth="a")

        response = await self.call("DELETE", f"/push-subscriptions?endpoint={mine}")

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not await PushSubscription.filter(endpoint=mine).exists()
        assert await PushSubscription.filter(endpoint=ENDPOINT).exists()  # 내 다른 기기는 그대로

    async def test_delete_missing_or_others_subscription_deletes_nothing_and_returns_204(self) -> None:
        # 구독이 있는지 알려 주지 않으려고 없을 때와 똑같이 204
        await PushSubscription.create(user=self.other, endpoint=ENDPOINT, p256dh="p", auth="a")

        others = await self.call("DELETE", f"/push-subscriptions?endpoint={ENDPOINT}")
        missing = await self.call("DELETE", "/push-subscriptions?endpoint=https://example.com/none")

        assert others.status_code == missing.status_code == status.HTTP_204_NO_CONTENT
        assert await PushSubscription.filter(endpoint=ENDPOINT, user_id=self.other.id).exists()
