"""실제 보내기 함수 web_push_send()와 워커 작업 run_dose_pushes() 테스트. pywebpush를 가짜로 바꿔 푸시 서버를 부르지 않습니다."""

from unittest.mock import patch

import pytest
from pywebpush import WebPushException

from app.core import config
from app.jobs import dose_push
from app.jobs.dose_push import PushGoneError, PushTarget, web_push_send

TARGET = PushTarget(endpoint="https://fcm.googleapis.com/fcm/send/abc", p256dh="p-key", auth="a-key")


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


def configured():
    return (
        patch.object(config, "VAPID_PRIVATE_KEY", "test-private-key"),
        patch.object(config, "VAPID_SUBJECT", "mailto:test@example.com"),
    )


async def test_web_push_send_passes_subscription_payload_and_vapid() -> None:
    calls: list[dict] = []

    def fake_webpush(**kwargs):
        calls.append(kwargs)

    key, subject = configured()
    with key, subject, patch.object(dose_push, "webpush", fake_webpush):
        await web_push_send(TARGET, '{"title":"다올"}')

    [call] = calls
    assert call["subscription_info"] == {"endpoint": TARGET.endpoint, "keys": {"p256dh": "p-key", "auth": "a-key"}}
    assert call["data"] == '{"title":"다올"}'
    assert call["vapid_private_key"] == "test-private-key"
    assert call["vapid_claims"] == {"sub": "mailto:test@example.com"}
    assert 0 < call["ttl"] <= 600  # 복용 시각 10분 뒤에는 보내지 않으므로 늦게 도착한 푸시는 버려도 됨


@pytest.mark.parametrize("status_code", [404, 410])
async def test_web_push_send_maps_gone_responses(status_code: int) -> None:
    def fake_webpush(**_kwargs):
        raise WebPushException("gone", response=FakeResponse(status_code))

    key, subject = configured()
    with key, subject, patch.object(dose_push, "webpush", fake_webpush), pytest.raises(PushGoneError):
        await web_push_send(TARGET, "{}")


@pytest.mark.parametrize("response", [FakeResponse(500), FakeResponse(429), None])
async def test_web_push_send_keeps_other_failures_as_errors(response) -> None:
    def fake_webpush(**_kwargs):
        raise WebPushException("fail", response=response)

    key, subject = configured()
    with key, subject, patch.object(dose_push, "webpush", fake_webpush):
        with pytest.raises(WebPushException):
            await web_push_send(TARGET, "{}")
