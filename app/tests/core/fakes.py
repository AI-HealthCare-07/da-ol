"""공용 코드(app/core) 테스트용 가짜 객체."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any


def text_response(
    text: str, *, stop_reason: str = "end_turn", input_tokens: int = 100, output_tokens: int = 20, cache_read: int = 0
) -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        usage=SimpleNamespace(
            input_tokens=input_tokens, output_tokens=output_tokens, cache_read_input_tokens=cache_read
        ),
    )


def thinking_only_response() -> SimpleNamespace:
    resp = text_response("")
    resp.content = [SimpleNamespace(type="thinking", thinking="")]
    return resp


class FakeAnthropic:
    """AsyncAnthropic 대신 씁니다. messages.create의 인자를 calls에 쌓고, 준비한 응답(또는 예외)을 차례로 돌려줍니다."""

    def __init__(self, responses: list[Any], *, delay: float = 0.0):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.delay = delay
        self.in_flight = 0
        self.max_in_flight = 0
        self.messages = SimpleNamespace(create=self._create)

    async def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            r = self.responses.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r
        finally:
            self.in_flight -= 1
