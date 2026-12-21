"""알림 테스트용 가짜 객체. 실제 푸시 서버를 부르지 않습니다(AGENTS.md 5장)."""

from app.jobs.dose_push import PushTarget


class FakePushSender:
    """send_dose_pushes()의 `send` 자리에 넣는 가짜. 보낸 것을 `calls`에 쌓고, `failures`에 넣은 endpoint는 그 예외를 냅니다."""

    def __init__(self, failures: dict[str, Exception] | None = None) -> None:
        self.calls: list[tuple[PushTarget, str]] = []
        self.failures = failures or {}

    async def __call__(self, target: PushTarget, payload: str) -> None:
        self.calls.append((target, payload))
        if target.endpoint in self.failures:
            raise self.failures[target.endpoint]
