"""7장 챗봇 API 테스트 (명세서 7-4 ~ 7-6)를 수행합니다. 테스트 DB를 사용하고, LLM은 가짜(FakeAnthropic), 생활 지침 검색은 mock을 사용합니다."""

import asyncio
import json
from contextlib import aclosing
from datetime import date, datetime, time, timedelta
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase
from tortoise.exceptions import OperationalError

from app.apis.v1.chat_routers import get_chat_llm
from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.core.jwt.tokens import AccessToken
from app.core.llm.client import LlmClient
from app.core.llm.embedding import EmbeddingFailed
from app.core.llm.prompts import CHAT_V2, load_prompt_text, register_prompts, reset_prompt_cache
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.drugs import Drug
from app.models.enums import (
    ChatMessageStatus,
    ChatMessageType,
    ChatRole,
    ChatVerifyStatus,
    DayType,
    DoseConditionType,
    DrugDataSource,
    MealType,
    ParsedBy,
    PrescriptionSource,
    TimeBasis,
)
from app.models.guides import PromptVersion
from app.models.prescriptions import DoseCondition, DoseSchedule, Prescription, PrescriptionItem
from app.models.users import HealthProfile, User
from app.services import chat_service
from app.services.chat_quota import DAILY_CHAT_LIMIT
from app.services.chat_service import CurrentDrug, build_user_content
from app.services.daily_routine import DEFAULT_ROUTINE, RoutineDay
from app.services.rag_search import RagHit
from app.tests.clock import default_routine_today
from app.tests.core.fakes import FakeAnthropic, stream_response

MODEL = "claude-haiku-5-5"
HIT = RagHit(
    chunk_id=1, rag_document_id=31, title="고혈압 생활 지침", section=None, content="싱겁게 드세요.", distance=0.2
)


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """`SSE` 텍스트를 `(이벤트명, data)` 목록으로 변환합니다."""
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


class TestChatApis(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        reset_prompt_cache()
        chat_service.clear_ingredient_drugs_cache()
        await PromptVersion.all().delete()
        await register_prompts(MODEL)
        self.user = await User.create(
            kakao_id="chat-1", nickname="챗봇API", name="홍길동", birth_date=date(1958, 3, 1), is_profile_completed=True
        )
        self.session = await ChatSession.create(user=self.user)
        self.search = patch.object(chat_service, "search_chunks", new=AsyncMock(return_value=[HIT]))
        self.search_mock = self.search.start()

    async def asyncTearDown(self) -> None:
        self.search.stop()
        app.dependency_overrides.pop(get_chat_llm, None)
        await super().asyncTearDown()

    def use_llm(self, *responses) -> FakeAnthropic:
        fake = FakeAnthropic(list(responses))
        llm = LlmClient(fake, model=MODEL, max_concurrency=4)
        app.dependency_overrides[get_chat_llm] = lambda: (lambda: llm)
        return fake

    async def add_drug(
        self, item_name: str = "가상정", ingredient_name: str = "가상성분", item_seq: str = "200000001"
    ) -> Drug:
        """복용 중인 약 1개(기본 가상정, 공공데이터 연결). 처방전 이름은 괄호를 뗀 제품명."""
        drug = await Drug.create(
            item_seq=item_seq, item_name=item_name, item_name_norm=item_name, ingredient_name=ingredient_name,
            efficacy="혈압을 낮춥니다.", precautions="어지러울 수 있습니다." + "가" * 3000,
            data_fetched_at=date(2026, 12, 1), data_source=DrugDataSource.EASY_DRUG,
        )  # fmt: skip
        prescription = await Prescription.create(user=self.user, source=PrescriptionSource.MANUAL)
        item = await PrescriptionItem.create(
            prescription=prescription, drug=drug, drug_name_raw=item_name.split("(")[0], dose_text="1정",
            times_per_day=1, start_date=default_routine_today(), total_days=30,
        )  # fmt: skip
        await DoseCondition.create(
            prescription_item=item, slot_no=1, condition_type=DoseConditionType.AFTER_MEAL, meal=MealType.BREAKFAST,
            offset_minutes=30, time_basis=TimeBasis.PRESCRIPTION, parsed_by=ParsedBy.RULE,
        )  # fmt: skip
        return drug

    async def post(self, path: str, body: dict | None = None):
        token = AccessToken.for_user(self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(path, json=body, headers={"Authorization": f"Bearer {token}"})

    async def ask(self, content: str, session_id: int | None = None):
        return await self.post(f"/api/v1/chat/sessions/{session_id or self.session.id}/messages", {"content": content})

    async def rows(self) -> tuple[ChatMessage, ChatMessage]:
        """이번 질문으로 저장된 (답변 행, 질문 행)을 반환합니다."""
        answer, question = await ChatMessage.filter(session_id=self.session.id).order_by("-id").limit(2)
        return answer, question

    async def test_create_session(self):
        response = await self.post("/api/v1/chat/sessions")
        assert response.status_code == status.HTTP_201_CREATED
        session = await ChatSession.get(id=response.json()["session_id"])
        assert session.user_id == self.user.id  # type: ignore[attr-defined]

    async def test_normal_answer_flow(self):
        drug = await self.add_drug()
        fake = self.use_llm(stream_response(["가상정은 ", "아침 식후에 드세요."]))
        response = await self.ask("가상정은 언제 먹어요?")

        assert response.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(response.text)
        assert [e for e, _ in events] == ["meta", "delta", "delta", "sources", "done"]
        assert events[3][1]["items"] == [
            {"drug_id": drug.id, "name": "의약품개요정보(e약은요): 가상정"},
            {"rag_document_id": 31, "name": "고혈압 생활 지침"},
        ]
        answer, question = await self.rows()
        assert events[0][1] == {"user_message_id": question.id, "masked_content": "가상정은 언제 먹어요?"}
        assert events[-1][1] == {"message_id": answer.id, "show_profile_link": True}
        assert (answer.status, answer.message_type) == (ChatMessageStatus.COMPLETED, ChatMessageType.NORMAL)
        assert answer.content == "가상정은 아침 식후에 드세요."
        assert answer.check_result is not None and answer.prompt_version_id is not None  # type: ignore[attr-defined]
        assert (answer.verify_status, answer.correction_note) == (ChatVerifyStatus.PASSED, None)
        assert question.verify_status == ChatVerifyStatus.NOT_NEEDED
        assert question.counts_toward_quota is True

        content = fake.calls[0]["messages"][-1]["content"]
        assert "- 가상정 / 성분명 가상성분 / 1일 1회 아침 식후 30분" in content
        assert "주의사항: 어지러울 수 있습니다." in content and "가" * 2001 not in content  # 칸마다 2,000자
        assert "[생활 지침 근거]\n고혈압 생활 지침\n싱겁게 드세요." in content
        assert "[건강 프로필]\n없음" in content
        assert content.endswith("[질문]\n가상정은 언제 먹어요?")
        assert fake.calls[0]["max_tokens"] == chat_service.CHAT_MAX_TOKENS

    async def test_prompt_dose_time_follows_chat_day(self):
        # 질문 처리가 chat_day()의 일과 종류 행으로 복용 시각을 넣는지 (명세 7-6, 4-10 '시간표 행')
        await self.add_drug()
        condition = await DoseCondition.get(prescription_item__prescription__user_id=self.user.id)
        await DoseSchedule.create(dose_condition=condition, day_type=DayType.WEEKDAY, calculated_time=time(8, 30))
        await DoseSchedule.create(dose_condition=condition, day_type=DayType.WEEKEND, calculated_time=time(10, 30))
        fake = self.use_llm(stream_response(["답"]))
        weekend = (default_routine_today(), RoutineDay(DayType.WEEKEND, DEFAULT_ROUTINE))
        with patch.object(chat_service, "chat_day", new=AsyncMock(return_value=weekend)):
            await self.ask("가상정은 언제 먹어요?")

        assert "1일 1회 아침 식후 30분 / 오늘 복용 시각 10:30" in fake.calls[0]["messages"][-1]["content"]

    async def test_meta_masks_name_and_phone(self):
        self.use_llm(stream_response(["답"]))
        response = await self.ask("홍길동인데 010-1234-5678 약 같이 먹어도 되나요?")
        _, data = parse_sse(response.text)[0]
        assert data["masked_content"] == "[이름]인데 [연락처] 약 같이 먹어도 되나요?"
        _, question = await self.rows()
        assert question.content == data["masked_content"]

    async def test_self_harm_has_no_answer(self):
        fake = self.use_llm()
        response = await self.ask("요즘 너무 힘들어서 죽고 싶어요")
        events = parse_sse(response.text)
        assert [e for e, _ in events] == ["meta", "emergency", "done"]
        assert events[1][1]["call"] == "109"
        assert fake.calls == []
        answer, question = await self.rows()
        assert answer.message_type == ChatMessageType.EMERGENCY_SELF_HARM
        assert question.counts_toward_quota is False

    async def test_physical_emergency_then_answer(self):
        self.use_llm(stream_response(["바로 119에 연락해 주세요."]))
        response = await self.ask("약을 한꺼번에 많이 먹었어요")
        assert [e for e, _ in parse_sse(response.text)] == ["meta", "emergency", "delta", "sources", "done"]
        answer, question = await self.rows()
        assert answer.message_type == ChatMessageType.EMERGENCY_PHYSICAL
        assert answer.verify_status == ChatVerifyStatus.PASSED  # 119 안내 후 LLM 답변도 검사 (명세 7-6 비고)
        assert question.counts_toward_quota is False

    async def use_up_quota(self) -> None:
        """오늘 질문 50개를 모두 쓴 상태로 만듭니다(다른 대화방)."""
        session = await ChatSession.create(user=self.user)
        for i in range(DAILY_CHAT_LIMIT):
            await ChatMessage.create(session=session, role=ChatRole.USER, content=f"질문 {i}")

    async def test_physical_emergency_over_limit_sends_notice_only(self):
        # 한도 초과 후 신체 응급: 119 안내만 송출, LLM 미호출, 사용량 제외 (#261 리뷰)
        await self.use_up_quota()
        fake = self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("약을 한꺼번에 많이 먹었어요")).text)
        assert [e for e, _ in events] == ["meta", "emergency", "done"]
        assert events[1][1]["call"] == "119"
        assert fake.calls == []
        answer, question = await self.rows()
        assert (answer.status, answer.message_type) == (
            ChatMessageStatus.COMPLETED,
            ChatMessageType.EMERGENCY_PHYSICAL,
        )
        assert answer.content == ""
        assert question.counts_toward_quota is False
        assert await chat_service.load_history(self.session.id, before_id=answer.id + 1) == []  # 빈 답변 LLM 전달 방지

    async def test_profile_link_after_notice_only_answer(self):
        # 119 안내만 보낸 답변은 답변 횟수에서 제외, 다음 첫 답변에 건강 프로필 안내 표시 (명세 7-6 비고)
        await self.use_up_quota()
        await self.ask("약을 한꺼번에 많이 먹었어요")
        await ChatMessage.filter(role=ChatRole.USER).update(counts_toward_quota=False)  # 다음 날 재현
        self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert events[-1][0] == "done"
        assert events[-1][1]["show_profile_link"] is True

    async def test_self_harm_over_limit_sends_notice(self):
        await self.use_up_quota()
        events = parse_sse((await self.ask("요즘 너무 힘들어서 죽고 싶어요")).text)
        assert [e for e, _ in events] == ["meta", "emergency", "done"]
        assert events[1][1]["call"] == "109"

    async def test_emergency_after_demo_closed_sends_notice_only(self):
        # 데모 전체 하루 AI 상한을 넘은 경우에도 119 안내 유지
        fake = self.use_llm(stream_response(["답"]))
        closed = AppError(status.HTTP_429_TOO_MANY_REQUESTS, ErrorCode.DEMO_CLOSED, "마감")
        with patch("app.apis.v1.chat_routers.check_demo_llm_budget", new=AsyncMock(side_effect=closed)):
            emergency = await self.ask("약을 한꺼번에 많이 먹었어요")
            normal = await self.ask("가상정은 언제 먹어요?")
        assert [e for e, _ in parse_sse(emergency.text)] == ["meta", "emergency", "done"]
        assert fake.calls == []
        assert normal.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    async def test_out_of_scope_over_limit_is_429(self):
        await self.use_up_quota()
        response = await self.ask("파이썬 코드 짜 줘")
        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert response.json()["code"] == "RATE_LIMITED"

    async def test_out_of_scope_skips_llm(self):
        fake = self.use_llm()
        response = await self.ask("파이썬 코드 짜 줘")
        events = parse_sse(response.text)
        assert [e for e, _ in events] == ["meta", "out_of_scope", "done"]
        assert events[1][1]["type"] == "unrelated"
        assert fake.calls == [] and self.search_mock.await_count == 0
        answer, question = await self.rows()
        assert answer.message_type == ChatMessageType.OUT_OF_SCOPE
        assert question.counts_toward_quota is False

    async def test_llm_failure_sends_error_without_done(self):
        self.use_llm(stream_response(["가상정은 "], stop_reason="refusal"))
        response = await self.ask("가상정은 언제 먹어요?")
        events = parse_sse(response.text)
        assert [e for e, _ in events] == ["meta", "delta", "error"]
        assert events[-1][1]["code"] == "EXTERNAL_API_ERROR"
        answer, question = await self.rows()
        assert answer.status == ChatMessageStatus.FAILED
        assert question.counts_toward_quota is False

    async def test_failed_check_sends_correction(self):
        await self.add_drug()
        self.use_llm(stream_response(["혈압이 괜찮아지면 ", "약을 끊으세요."]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "delta", "correction", "sources", "done"]
        assert events[3][1] == {"types": ["forbidden"], "text": chat_service.CORRECTION_TEXT}
        answer, _ = await self.rows()
        assert answer.verify_status == ChatVerifyStatus.CORRECTED
        assert answer.correction_note == chat_service.CORRECTION_TEXT

    async def test_brand_name_in_answer_sends_correction(self):
        await self.add_drug()
        self.use_llm(stream_response(["머리가 아프면 타이레놀을 같이 드셔도 돼요."]))
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"타이레놀"}))):
            events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert events[2] == ("correction", {"types": ["unknown_drug"], "text": chat_service.CORRECTION_TEXT})

    async def test_drug_names_failure_keeps_answer(self):
        await self.add_drug()
        self.use_llm(stream_response(["가상정은 아침 식후에 드세요."]))
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(side_effect=RuntimeError("db"))):
            events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        answer, _ = await self.rows()
        assert (answer.status, answer.verify_status) == (ChatMessageStatus.COMPLETED, ChatVerifyStatus.PASSED)

    async def test_check_error_is_not_needed(self):
        await self.add_drug()
        self.use_llm(stream_response(["가상정은 아침 식후에 드세요."]))
        with patch.object(chat_service, "check_full", return_value=None):
            events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        answer, _ = await self.rows()
        assert (answer.status, answer.check_result) == (ChatMessageStatus.COMPLETED, None)
        assert answer.verify_status == ChatVerifyStatus.NOT_NEEDED

    async def test_drug_in_earlier_question_passes(self):
        await self.add_drug()
        self.use_llm(
            stream_response(["약사에게 물어보세요."]), stream_response(["타이레놀을 드시기 전에 약사에게 물어보세요."])
        )
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"타이레놀"}))):
            await self.ask("가상정이랑 타이레놀 같이 먹어도 돼요?")
            events = parse_sse((await self.ask("그럼 얼마나 띄워서 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        answer, _ = await self.rows()
        assert answer.verify_status == ChatVerifyStatus.PASSED

    async def test_drug_in_earlier_answer_still_corrected(self):
        await self.add_drug()
        self.use_llm(
            stream_response(["타이레놀과 같이 드셔도 돼요."]),
            stream_response(["타이레놀을 드시기 전에 약사에게 물어보세요."]),
        )
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"타이레놀"}))):
            await self.ask("가상정은 언제 먹어요?")
            events = parse_sse((await self.ask("그럼 얼마나 띄워서 먹어요?")).text)
        assert ("correction", {"types": ["unknown_drug"], "text": chat_service.CORRECTION_TEXT}) in events

    async def test_search_failure_answers_with_drugs_only(self):
        drug = await self.add_drug()
        self.search_mock.side_effect = EmbeddingFailed("status=500")
        self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        assert events[2][1]["items"] == [{"drug_id": drug.id, "name": "의약품개요정보(e약은요): 가상정"}]

    async def test_search_db_error_answers_with_drugs_only(self):
        drug = await self.add_drug()
        self.search_mock.side_effect = OperationalError("rag_chunks 조회 실패")
        self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        assert events[2][1]["items"] == [{"drug_id": drug.id, "name": "의약품개요정보(e약은요): 가상정"}]

    async def test_slow_search_answers_with_drugs_only(self):
        drug = await self.add_drug()

        async def slow_search(*_args, **_kwargs):
            await asyncio.sleep(5)
            return [HIT]

        self.search_mock.side_effect = slow_search
        self.use_llm(stream_response(["답"]))
        with patch.object(chat_service, "GUIDELINE_SEARCH_TIMEOUT_SEC", 0.01):
            events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in events] == ["meta", "delta", "sources", "done"]
        assert events[2][1]["items"] == [{"drug_id": drug.id, "name": "의약품개요정보(e약은요): 가상정"}]

    async def test_visit_only_question_skips_guideline_search(self):
        await self.add_drug()
        fake = self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("내일 병원 가도 돼?")).text)
        assert events[-2] == ("sources", {"items": []})
        assert "[생활 지침 근거]\n없음" in fake.calls[0]["messages"][-1]["content"]
        self.search_mock.assert_not_awaited()

    async def add_two_drugs(self) -> tuple[Drug, Drug]:
        """실제 공공데이터 이름의 복용 중인 약 2개(노바스크정, 리피토정)."""
        norvasc = await self.add_drug("노바스크정5밀리그람(암로디핀베실산염)", "암로디핀베실산염", "200000002")
        lipitor = await self.add_drug(
            "리피토정10밀리그램(아토르바스타틴칼슘삼수화물)", "아토르바스타틴칼슘삼수화물", "200000003"
        )
        return norvasc, lipitor

    async def ask_sources(self, question: str, *answer: str) -> tuple[list[int], list[dict], str]:
        """질문 1번을 보내고 (`sources` 약 drug_id 목록, `sources` 전체 항목, LLM에 넣은 마지막 메시지)를 반환합니다."""
        fake = self.use_llm(stream_response(list(answer)))
        events = parse_sse((await self.ask(question)).text)
        assert events[-2][0] == "sources"
        items = events[-2][1]["items"]
        return [i["drug_id"] for i in items if "drug_id" in i], items, fake.calls[0]["messages"][-1]["content"]

    async def test_sources_only_drug_in_question(self):
        norvasc, _ = await self.add_two_drugs()
        drug_ids, _, content = await self.ask_sources("노바스크정 먹고 나서 어지러워요", "천천히 일어나 보세요.")
        assert drug_ids == [norvasc.id]
        # [약 정보 근거]에는 질문에 나온 약만, [복용 중인 약]에는 모두 넣음 (7-6 ④)
        assert "## 노바스크정5밀리그람(암로디핀베실산염)" in content
        assert "## 리피토정10밀리그램(아토르바스타틴칼슘삼수화물)" not in content
        assert "리피토정10밀리그램" in content.split("[약 정보 근거]")[0]

    async def test_sources_only_drug_in_answer(self):
        _, lipitor = await self.add_two_drugs()
        drug_ids, _, _ = await self.ask_sources("콜레스테롤 약은 언제 먹어요?", "리피토정은 ", "저녁에 드셔도 돼요.")
        assert drug_ids == [lipitor.id]

    async def test_sources_without_mentioned_drug_keeps_guideline_only(self):
        await self.add_two_drugs()
        _, items, _ = await self.ask_sources("운동은 언제 하면 좋아요?", "식사 뒤에 가볍게 걸어 보세요.")
        assert items == [{"rag_document_id": 31, "name": "고혈압 생활 지침"}]

    async def test_sources_drug_by_ingredient_name(self):
        norvasc, lipitor = await self.add_two_drugs()
        drug_ids, _, _ = await self.ask_sources("혈압약 성분이 궁금해요", "암로디핀 성분은 혈압을 낮춰요.")
        assert drug_ids == [norvasc.id]
        drug_ids, _, _ = await self.ask_sources("고지혈증 약 성분이 뭐예요?", "아토르바스타틴 성분이에요.")
        assert drug_ids == [lipitor.id]

    async def test_evidence_all_drugs_without_drug_name(self):
        # 질문에 복용 중인 약 이름이 없으면 [약 정보 근거]에 모두 넣음 (7-6 ④)
        await self.add_two_drugs()
        _, _, content = await self.ask_sources("콜레스테롤 약은 언제 먹어요?", "저녁에 드셔도 돼요.")
        assert "## 노바스크정5밀리그람(암로디핀베실산염)" in content
        assert "## 리피토정10밀리그램(아토르바스타틴칼슘삼수화물)" in content

    async def test_evidence_ignores_earlier_question(self):
        # 앞 질문의 약은 기준에서 제외. 다음 질문에 약 이름이 없으면 모두 넣음 (7-6 ④)
        await self.add_two_drugs()
        await self.ask_sources("노바스크정 먹고 어지러워요", "천천히 일어나 보세요.")
        _, _, content = await self.ask_sources("내 약 중에 자몽 조심할 거 있어?", "약사에게 물어봐 주세요.")
        assert "## 리피토정10밀리그램(아토르바스타틴칼슘삼수화물)" in content

    async def test_sources_skip_drug_not_in_evidence(self):
        # 답변에 이름이 나와도 근거로 넣지 않은 약은 sources에서 제외 (7-6 ⑧)
        norvasc, _ = await self.add_two_drugs()
        drug_ids, _, _ = await self.ask_sources("노바스크정 먹고 어지러워요", "리피토정은 ", "상관없어요.")
        assert drug_ids == [norvasc.id]

    async def test_current_drug_name_without_dose_is_in_scope(self):
        # 건강 관련 낱말 없이 복용 중인 약 이름만 있는 질문. 이름은 괄호·용량을 뗀 제품명·성분명으로 찾음
        norvasc, lipitor = await self.add_two_drugs()
        for question in ("노바스크정이랑 리피토정 같이 돼?", "암로디핀이랑 아토르바스타틴 같이 돼?"):
            drug_ids, _, _ = await self.ask_sources(question, "함께 드셔도 돼요.")
            assert drug_ids == [norvasc.id, lipitor.id]

    async def test_current_drug_name_ignores_case(self):
        # 영문 대문자가 섞인 약 이름 질문도 복용 중인 약으로 찾음 (#305 리뷰)
        drug = await self.add_drug(
            "울트라셋ER세미정(트라마돌염산염,아세트아미노펜)", "트라마돌염산염,아세트아미노펜", "200000004"
        )
        drug_ids, _, _ = await self.ask_sources("울트라셋ER세미정이랑 타이레놀 같이 돼?", "함께 드셔도 돼요.")
        assert drug_ids == [drug.id]

    async def add_other_drug(
        self,
        item_name: str,
        item_name_norm: str,
        item_seq: str,
        is_oral: bool | None = None,
        ingredient_name: str | None = None,
    ) -> Drug:
        """복용 중이 아닌 약 1개(처방 없이 drugs 행만)."""
        return await Drug.create(
            item_seq=item_seq, item_name=item_name, item_name_norm=item_name_norm, efficacy="열을 내립니다.",
            usage_text="1일 3회 복용합니다.",
            is_oral=is_oral, ingredient_name=ingredient_name, data_fetched_at=date(2026, 12, 1),
            data_source=DrugDataSource.EASY_DRUG,
        )  # fmt: skip

    async def test_asked_drug_goes_to_evidence_and_sources(self):
        # 질문에 나온 복용 중이 아닌 약: 같은 상표 중 이름이 가장 짧은 1개를 근거·sources에 넣음 (7-6 ④⑧)
        current = await self.add_drug()
        tylenol = await self.add_other_drug(
            "타이레놀정500밀리그람(아세트아미노펜)", "타이레놀정500mg", "300000001", ingredient_name="아세트아미노펜"
        )
        await self.add_other_drug("타이레놀8시간이알서방정(아세트아미노펜)", "타이레놀8시간이알서방정", "300000002")
        names = frozenset({"가상정", "타이레놀", "타이레놀정"})
        answer_text = "타이레놀정500밀리그람은 아세트아미노펜 성분이라 물어보세요."
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            drug_ids, _, content = await self.ask_sources("가상정이랑 타이레놀 같이 먹어도 돼요?", answer_text)
        assert drug_ids == [current.id, tylenol.id]
        assert (
            "## 타이레놀정500밀리그람(아세트아미노펜) (복용 중이 아닌 약)\n성분명: 아세트아미노펜\n효능: 열을 내립니다."
            in content
        )
        assert "1일 3회" not in content  # 복용 중이 아닌 약은 사용법(용량·횟수 숫자) 제외
        assert "타이레놀" not in content.split("[약 정보 근거]")[0]  # [복용 중인 약]에는 넣지 않음
        answer, _ = await self.rows()
        assert answer.verify_status == ChatVerifyStatus.PASSED  # 근거로 준 제품명·성분명이라 unknown_drug 아님

    async def test_asked_drug_only_question_is_in_scope(self):
        # 건강 관련 낱말 없이 복용 중이 아닌 약 이름만 있는 질문도 범위 안. 최대 2개, 질문에 나온 순서
        tylenol = await self.add_other_drug("타이레놀정500밀리그람(아세트아미노펜)", "타이레놀정500mg", "300000001")
        advil = await self.add_other_drug("애드빌정200밀리그램(이부프로펜)", "애드빌정200mg", "300000003")
        await self.add_other_drug("게보린정", "게보린정", "300000004")
        names = frozenset({"타이레놀", "애드빌", "게보린"})
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            drug_ids, _, content = await self.ask_sources("타이레놀이랑 애드빌, 게보린 같이 돼?", "물어보세요.")
        assert drug_ids == [tylenol.id, advil.id]
        assert "## 게보린정" not in content

    async def test_asked_stems_skip_nested_and_current(self):
        names = frozenset({"타이레놀", "타이레놀정", "가상정", "애드빌", "비타"})
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            stems = await chat_service.find_asked_stems("애드빌이랑 타이레놀정, 가상정 비타민", ["가상정", "가상성분"])
        assert stems == ["애드빌", "타이레놀정"]  # 긴 줄기 안의 줄기·복용 중인 약·2글자 줄기 제외

    async def test_asked_stems_need_word_start_and_josa(self):
        # 실제 drugs 사전에 있는 공통 앞부분·줄기. 낱말 중간·다른 낱말의 앞부분·일상 낱말은 약으로 보지 않음
        names = frozenset({"프로그", "다이어", "로이드", "크레아", "어린이", "타이레놀", "이지엔"})
        question = "다이어트 프로그램이랑 스테로이드 연고, 크레아틴, 어린이도 타이레놀이랑 이지엔6 같이 돼?"
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            stems = await chat_service.find_asked_stems(question, [])
        assert stems == ["타이레놀", "이지엔"]

    async def test_asked_stems_skip_ingredient_prefix(self):
        # 성분명 앞부분("아세트")은 여러 약에 해당하므로 제외, 성분명 전체는 찾음
        await self.add_other_drug("타놀정(아세트아미노펜)", "타놀정", "300000011", ingredient_name="아세트아미노펜")
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"아세트"}))):
            assert await chat_service.find_asked_stems("아세트 어쩌구 하는 약을 처방 받았어", []) == []
            assert await chat_service.find_asked_stems("아세트아미노펜 처방 받았어", []) == ["아세트아미노펜"]

    async def test_asked_drug_skips_non_oral(self):
        # 먹는 약이 아닌 제품(is_oral = False)은 이름이 더 짧아도 근거에 넣지 않음, 모르는 값(NULL)은 넣음
        await self.add_other_drug("타이레놀주(아세트아미노펜)", "타이레놀주", "300000005", is_oral=False)
        tylenol = await self.add_other_drug("타이레놀정500밀리그람(아세트아미노펜)", "타이레놀정500mg", "300000001")
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"타이레놀"}))):
            drug_ids, _, _ = await self.ask_sources("타이레놀 먹어도 돼요?", "물어보세요.")
        assert drug_ids == [tylenol.id]

    async def test_asked_drug_prefers_domestic(self):
        # 이름이 더 짧아도 수출용 제품은 국내 제품 뒤. 수출용 제품만 있는 줄기는 수출용 제품을 넣음
        await self.add_other_drug("까스활명수액(Gas Whal Myung Su) (수출용)", "까스활명수액", "300000006")
        domestic = await self.add_other_drug("까스활명수큐액", "까스활명수큐액", "300000007")
        export_only = await self.add_other_drug("탐부틴정(말레인산트리메부틴)(수출용)", "탐부틴정", "300000008")
        names = frozenset({"까스활명수", "탐부틴"})
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            drug_ids, _, _ = await self.ask_sources("까스활명수랑 탐부틴 같이 먹어도 돼요?", "물어보세요.")
        assert drug_ids == [domestic.id, export_only.id]

    async def test_asked_drug_by_ingredient_name(self):
        # 성분명만 쓴 질문도 성분이 1개인 먹는 약을 근거로 넣고, 생활 지침은 검색하지 않음
        await self.add_other_drug(
            "코다론주사(아미오다론염산염)", "코다론주사", "300000009", is_oral=False, ingredient_name="아미오다론염산염"
        )
        cordarone = await self.add_other_drug(
            "코다론정(아미오다론염산염)", "코다론정", "300000010", is_oral=True, ingredient_name="아미오다론염산염"
        )
        names = frozenset({"코다론", "코다론정"})
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            for question in (
                "아미오다론 처방 받았어",
                "아미오다론염산염 처방 받았어",
                "아미오다론정200mg 처방 받았어",
                "아미오다론정200밀리그램 처방 받았어",
                "코다론정50마이크로그램 처방 받았어",
                "코다론정5/100mg 처방 받았어",
                "아미오다론 하루에 몇 번 먹어?",
                "코다론입니다",
                "코다론이다",
                "코다론이야",
                "코다론(아미오다론) 처방 받았어",
            ):
                drug_ids, items, content = await self.ask_sources(question, "약사에게 물어보세요.")
                assert drug_ids == [cordarone.id]
                assert len(items) == 1  # 생활 지침 문서 없음
                assert "## 코다론정(아미오다론염산염) (복용 중이 아닌 약)" in content
                assert "성분명: 아미오다론염산염" in content
        self.search_mock.assert_not_awaited()

    async def test_asked_drug_skips_ingredient_of_chosen_drug(self):
        # "상품명(성분명)" 표기. 같은 성분의 다른 제품이 최대 2개 자리를 차지해 애드빌이 빠지지 않음
        await self.add_other_drug("타놀정(아세트아미노펜)", "타놀정", "300000011", ingredient_name="아세트아미노펜")
        tylenol = await self.add_other_drug(
            "타이레놀정500밀리그람(아세트아미노펜)", "타이레놀정500mg", "300000001", ingredient_name="아세트아미노펜"
        )
        advil = await self.add_other_drug(
            "애드빌정200밀리그램(이부프로펜)", "애드빌정200mg", "300000003", ingredient_name="이부프로펜"
        )
        names = frozenset({"타놀정", "타이레놀", "애드빌"})
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=names)):
            for question in (
                "타이레놀(아세트아미노펜)이랑 애드빌 같이 돼?",
                "아세트아미노펜(타이레놀)이랑 애드빌 같이 돼?",
            ):
                drug_ids, _, _ = await self.ask_sources(question, "물어보세요.")
                assert drug_ids == [tylenol.id, advil.id]

    async def test_answer_uses_chat_v2(self):
        await self.add_drug()
        fake = self.use_llm(stream_response(["답"]))
        await self.ask("가상정은 언제 먹어요?")
        assert fake.calls[0]["system"] == load_prompt_text(CHAT_V2)

    async def test_asked_drug_with_topic_searches_guideline(self):
        await self.add_other_drug(
            "코다론정(아미오다론염산염)", "코다론정", "300000010", ingredient_name="아미오다론염산염"
        )
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(return_value=frozenset({"코다론"}))):
            await self.ask_sources("아미오다론 처방 받았는데 운동해도 돼?", "약사에게 물어보세요.")
        self.search_mock.assert_awaited_once()

    async def test_asked_drug_names_failure_keeps_current_drugs(self):
        drug = await self.add_drug()
        with patch.object(chat_service, "load_drug_names", new=AsyncMock(side_effect=RuntimeError("db"))):
            drug_ids, _, _ = await self.ask_sources("가상정이랑 타이레놀 같이 먹어도 돼요?", "약사에게 물어보세요.")
        assert drug_ids == [drug.id]

    async def test_history_has_completed_normal_turns_only(self):
        rows = [
            (ChatRole.USER, "이전 질문", ChatMessageType.NORMAL, ChatMessageStatus.COMPLETED),
            (ChatRole.ASSISTANT, "이전 답", ChatMessageType.NORMAL, ChatMessageStatus.COMPLETED),
            (ChatRole.USER, "파이썬 코드 짜 줘", ChatMessageType.NORMAL, ChatMessageStatus.COMPLETED),
            (ChatRole.ASSISTANT, "범위 밖 안내", ChatMessageType.OUT_OF_SCOPE, ChatMessageStatus.COMPLETED),
            (ChatRole.USER, "실패한 질문", ChatMessageType.NORMAL, ChatMessageStatus.COMPLETED),
            (ChatRole.ASSISTANT, "", ChatMessageType.NORMAL, ChatMessageStatus.FAILED),
        ]
        for role, content, message_type, msg_status in rows:
            await ChatMessage.create(
                session=self.session, role=role, content=content, message_type=message_type, status=msg_status
            )
        fake = self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        messages = fake.calls[0]["messages"]
        assert messages[:2] == [{"role": "user", "content": "이전 질문"}, {"role": "assistant", "content": "이전 답"}]
        assert len(messages) == 3
        assert events[-1][1]["show_profile_link"] is False  # 해당 대화방의 최초 응답이 아님

    async def test_profile_goes_to_prompt_without_name(self):
        await HealthProfile.create(user=self.user, is_smoker=False, drinks_per_week=2)
        fake = self.use_llm(stream_response(["답"]))
        events = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        content = fake.calls[0]["messages"][-1]["content"]
        assert '"age_group": "60대"' in content and '"drinks_per_week": 2' in content
        assert "홍길동" not in content and "1958" not in content
        assert events[-1][1]["show_profile_link"] is False

    async def test_other_users_session_is_404(self):
        other = await User.create(kakao_id="chat-2", nickname="다른회원")
        session = await ChatSession.create(user=other)
        response = await self.ask("가상정은 언제 먹어요?", session_id=session.id)
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["code"] == "NOT_FOUND"

    async def test_answer_in_progress_is_409(self):
        await ChatMessage.create(
            session=self.session, role=ChatRole.ASSISTANT, content="", status=ChatMessageStatus.STREAMING
        )
        response = await self.ask("가상정은 언제 먹어요?")
        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "ANSWER_IN_PROGRESS"

    async def test_stale_streaming_becomes_failed(self):
        asked = await ChatMessage.create(session=self.session, role=ChatRole.USER, content="앞 질문")
        stale = await ChatMessage.create(
            session=self.session, role=ChatRole.ASSISTANT, content="", status=ChatMessageStatus.STREAMING
        )
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=chat_service.ANSWER_LOCK_SECONDS + 1)
        await ChatMessage.filter(id=stale.id).update(created_at=old)
        self.use_llm(stream_response(["답"]))
        response = await self.ask("가상정은 언제 먹어요?")
        assert response.status_code == status.HTTP_200_OK
        assert (await ChatMessage.get(id=stale.id)).status == ChatMessageStatus.FAILED
        assert (await ChatMessage.get(id=asked.id)).counts_toward_quota is False  # 실패한 앞 질문만 사용량에서 제외
        _, question = await self.rows()
        assert question.counts_toward_quota is True

    async def test_stale_answer_in_other_session_restores_quota(self):
        # 다른 대화방의 끊긴 답변도 한도 검사 전에 failed로 변경, 마지막 질문의 사용량 제외 (CHAT-006)
        await self.use_up_quota()
        asked = await ChatMessage.filter(session__user_id=self.user.id, role=ChatRole.USER).order_by("-id").first()
        assert asked is not None
        stale = await ChatMessage.create(
            session_id=asked.session_id,  # type: ignore[attr-defined]
            role=ChatRole.ASSISTANT,
            content="",
            status=ChatMessageStatus.STREAMING,
        )
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=chat_service.ANSWER_LOCK_SECONDS + 1)
        await ChatMessage.filter(id=stale.id).update(created_at=old)
        self.use_llm(stream_response(["답"]))
        response = await self.ask("가상정은 언제 먹어요?")
        assert response.status_code == status.HTTP_200_OK
        assert (await ChatMessage.get(id=stale.id)).status == ChatMessageStatus.FAILED
        assert (await ChatMessage.get(id=asked.id)).counts_toward_quota is False

    async def test_start_message_fails_only_own_stale_answers(self):
        # start_message() 단독 호출에도 본인의 끊긴 질문만 사용량에서 제외, 다른 회원의 답변은 유지 (CHAT-006, #374 리뷰)
        other = await User.create(kakao_id="chat-2", nickname="다른회원")
        other_session = await ChatSession.create(user=other)
        old = datetime.now(config.TIMEZONE) - timedelta(seconds=chat_service.ANSWER_LOCK_SECONDS + 1)
        rows = []
        for session in (self.session, other_session):
            asked = await ChatMessage.create(session=session, role=ChatRole.USER, content="앞 질문")
            stale = await ChatMessage.create(
                session=session, role=ChatRole.ASSISTANT, content="", status=ChatMessageStatus.STREAMING
            )
            await ChatMessage.filter(id=stale.id).update(created_at=old)
            rows.append((asked, stale))
        await chat_service.start_message(self.session.id, self.user, "새 질문", is_recommended_question=False)
        for asked, stale in rows:
            await asked.refresh_from_db()
            await stale.refresh_from_db()
        (my_question, my_answer), (other_question, other_answer) = rows
        assert (my_question.counts_toward_quota, my_answer.status) == (False, ChatMessageStatus.FAILED)
        assert (other_question.counts_toward_quota, other_answer.status) == (True, ChatMessageStatus.STREAMING)

    async def test_empty_question_is_422(self):
        for content in ("", " \n "):  # 공백만 보낸 질문 포함(명세 7-6)
            response = await self.ask(content)
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    async def test_disconnect_closes_llm_and_marks_failed(self):
        # 회원 연결 종료: 첫 `delta` 이후 중단 → `Claude` 스트림 종료, 답변 `failed`, 사용량 제외
        fake = self.use_llm(stream_response(["가상정은 ", "식후에 ", "드세요."]))
        get_llm = app.dependency_overrides[get_chat_llm]()
        turn = await chat_service.start_message(
            self.session.id, self.user, "가상정은 언제 먹어요?", is_recommended_question=False
        )
        async with aclosing(chat_service.stream_answer(turn, self.user, get_llm)) as events:
            async for event, _ in events:
                if event == "delta":
                    break
        assert fake.streams[0].closed is True
        assert (await ChatMessage.get(id=turn.answer_id)).status == ChatMessageStatus.FAILED
        assert (await ChatMessage.get(id=turn.user_message_id)).counts_toward_quota is False

    async def test_late_answer_does_not_overwrite_failed(self):
        # 60초 경과 후 다른 질문으로 이미 failed 처리된 경우, 늦게 완료되더라도 completed로 덮어쓰지 않고 error 이벤트 송출
        self.use_llm(stream_response(["가상정은 ", "식후에 드세요."]))
        get_llm = app.dependency_overrides[get_chat_llm]()
        turn = await chat_service.start_message(
            self.session.id, self.user, "가상정은 언제 먹어요?", is_recommended_question=False
        )
        events = []
        async with aclosing(chat_service.stream_answer(turn, self.user, get_llm)) as stream:
            async for event, _ in stream:
                events.append(event)
                if event == "delta":  # 답변 도중 60초 경과 후 들어온 다른 질문의 failed 처리 재현
                    await ChatMessage.filter(id=turn.answer_id).update(status=ChatMessageStatus.FAILED)
        assert events[-1] == "error" and "done" not in events
        answer = await ChatMessage.get(id=turn.answer_id)
        assert (answer.status, answer.content) == (ChatMessageStatus.FAILED, "")

    async def test_missing_llm_key_still_handles_404_and_notice(self):
        # API 키가 없어도 404·범위 밖 안내는 동작, LLM이 필요한 질문은 error 송출 (CI 환경과 같은 조건)
        missing_key = ValueError("ANTHROPIC_API_KEY가 비어 있어요")
        with patch("app.apis.v1.chat_routers.get_llm_client", side_effect=missing_key):
            other = await User.create(kakao_id="chat-3", nickname="다른회원3")
            response = await self.ask("가상정은 언제 먹어요?", session_id=(await ChatSession.create(user=other)).id)
            assert response.status_code == status.HTTP_404_NOT_FOUND
            out_of_scope = parse_sse((await self.ask("파이썬 코드 짜 줘")).text)
            normal = parse_sse((await self.ask("가상정은 언제 먹어요?")).text)
        assert [e for e, _ in out_of_scope] == ["meta", "out_of_scope", "done"]
        assert [e for e, _ in normal] == ["meta", "error"]
        answer, _ = await self.rows()
        assert answer.status == ChatMessageStatus.FAILED


def test_permit_drug_evidence_keeps_interaction_and_side_effects():
    # 허가정보 약: 이상반응은 부작용 칸, 상호작용은 별도 칸으로 분리 (주의사항 앞 2,000자 자르기로 누락 방지)
    precautions = "\n".join(
        [
            "1. 경고", "경고 문장" + "가" * 230,
            "2. 다음 환자에는 투여하지 말 것", "금기 문장" + "나" * 700,
            "3. 이상반응", "이상반응 문장" + "다" * 2390,
            "4. 일반적 주의", "일반적 주의 문장",
            "5. 상호작용", "상호작용 문장" + "마" * 1890,
        ]
    )  # fmt: skip
    drug = Drug(item_name="가상허가정", precautions=precautions, data_source=DrugDataSource.PERMIT)
    current = CurrentDrug(name="가상허가정", ingredient_name=None, summary="1일 1회", dose_times=[], drug=drug)
    content = build_user_content("같이 먹어도 되나요?", [current], [], None)
    assert "주의사항: 1. 경고" in content and "금기 문장" in content and "일반적 주의 문장" in content
    assert "상호작용: 5. 상호작용\n상호작용 문장" in content
    assert "부작용: 3. 이상반응\n이상반응 문장" in content
