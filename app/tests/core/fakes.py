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


def stream_response(chunks: list[str], *, stop_reason: str = "end_turn", output_tokens: int = 20) -> SimpleNamespace:
    """스트림 응답. chunks는 text_stream이 차례로 내보낼 조각, 최종 응답 본문은 조각을 이은 글자."""
    resp = text_response("".join(chunks), stop_reason=stop_reason, output_tokens=output_tokens)
    resp.chunks = list(chunks)
    return resp


def thinking_only_response() -> SimpleNamespace:
    resp = text_response("")
    resp.content = [SimpleNamespace(type="thinking", thinking="")]
    return resp


class FakeStream:
    """messages.stream()이 반환하는 객체 대신 사용합니다. 종료 시 closed가 True."""

    def __init__(self, response: Any):
        self.response = response
        self.closed = False
        self.text_stream = self._texts()

    async def _texts(self):
        for chunk in self.response.chunks:
            yield chunk

    async def get_final_message(self) -> Any:
        return self.response

    async def __aenter__(self) -> FakeStream:
        if isinstance(self.response, BaseException):
            raise self.response
        return self

    async def __aexit__(self, *exc: Any) -> None:
        self.closed = True


class FakeAnthropic:
    """AsyncAnthropic 대신 사용합니다. messages.create·stream의 인자를 calls에 누적하고, 준비한 응답(또는 예외)을 차례로 반환합니다."""

    def __init__(self, responses: list[Any], *, delay: float = 0.0):
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.delay = delay
        self.in_flight = 0
        self.max_in_flight = 0
        self.streams: list[FakeStream] = []
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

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

    def _stream(self, **kwargs: Any) -> FakeStream:
        self.calls.append(kwargs)
        stream = FakeStream(self.responses.pop(0))
        self.streams.append(stream)
        return stream
