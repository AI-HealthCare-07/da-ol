"""진료 준비 질문 목록 API·연동 함수 테스트 (명세 7-E, REQ-MED-015). 담당: 재경"""

from datetime import date

from httpx import ASGITransport, AsyncClient
from starlette import status
from tortoise.contrib.test import TestCase

from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.chats import ChatMessage, ChatSession
from app.models.enums import (
    ChatRole,
    GuideType,
    PrescriptionSource,
    QuestionReason,
    QuestionSource,
    QuestionTarget,
)
from app.models.guides import Guide
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import User
from app.models.visit_questions import VisitQuestion
from app.services.visit_question_service import (
    add_auto_question,
    delete_unasked_auto_questions_for_prescription,
    resolve_questions_for_item,
)


class VisitQuestionTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-vq-1", nickname="질문테스터", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-vq-other", nickname="다른회원", is_profile_completed=True)

    @staticmethod
    def _auth_headers(user: User) -> dict[str, str]:
        return {"Authorization": f"Bearer {AccessToken.for_user(user)}"}

    async def test_visit_questions_manual_crud_and_target_move(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. 초기 빈 목록
            empty_res = await client.get("/api/v1/visit-questions", headers=self._auth_headers(self.user))
            assert empty_res.status_code == status.HTTP_200_OK
            assert empty_res.json() == {"hospital_count": 0, "pharmacy_count": 0, "questions": []}

            # 2. 직접 작성 (target 생략 시 기본 hospital)
            create_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"question_text": "혈압약 용량을 줄여도 될까요?"},
            )
            assert create_res.status_code == status.HTTP_201_CREATED
            created = create_res.json()
            assert created["source"] == "manual"
            assert created["reason"] == "user_written"
            assert created["target"] == "hospital"
            assert created["is_asked"] is False
            assert created["is_resolved"] is False
            qid = created["id"]

            # 3. 다른 회원은 수정·삭제 시 404
            other_patch = await client.patch(
                f"/api/v1/visit-questions/{qid}",
                headers=self._auth_headers(self.other),
                json={"is_asked": True},
            )
            assert other_patch.status_code == status.HTTP_404_NOT_FOUND

            # 4. 약국으로 이동 + 물어봤어요 체크 + 답변 메모 저장 + 질문 문구 수정
            patch_res = await client.patch(
                f"/api/v1/visit-questions/{qid}",
                headers=self._auth_headers(self.user),
                json={
                    "target": "pharmacy",
                    "is_asked": True,
                    "answer_memo": "다음 진료 전까지 임의로 줄이지 말라고 하심",
                    "question_text": "혈압약 아침 복용 후 어지러운데 조절이 필요할까요?",
                },
            )
            assert patch_res.status_code == status.HTTP_200_OK
            patched = patch_res.json()
            assert patched["target"] == "pharmacy"
            assert patched["is_asked"] is True
            assert patched["answer_memo"] == "다음 진료 전까지 임의로 줄이지 말라고 하심"
            assert patched["question_text"] == "혈압약 아침 복용 후 어지러운데 조절이 필요할까요?"

            # 5. target 필터 조회
            hosp_res = await client.get(
                "/api/v1/visit-questions",
                params={"target": "hospital"},
                headers=self._auth_headers(self.user),
            )
            assert hosp_res.json()["hospital_count"] == 0
            assert hosp_res.json()["pharmacy_count"] == 1
            assert hosp_res.json()["questions"] == []

            # 6. 삭제
            del_res = await client.delete(f"/api/v1/visit-questions/{qid}", headers=self._auth_headers(self.user))
            assert del_res.status_code == status.HTTP_204_NO_CONTENT

    async def test_visit_questions_button_creation_and_validation(self) -> None:
        prescription = await Prescription.create(
            user=self.user, source=PrescriptionSource.MANUAL, hospital_name="다올내과의원"
        )
        item = await PrescriptionItem.create(
            prescription=prescription,
            drug_name_raw="타이레놀정500밀리그램",
            dose_text="1정",
            times_per_day=3,
            start_date=date(2026, 12, 14),
            total_days=5,
        )
        guide = await Guide.create(user=self.user, prescription=prescription, guide_type=GuideType.MEDICATION)
        session = await ChatSession.create(user=self.user, title="용량 문의")
        message = await ChatMessage.create(session=session, role=ChatRole.ASSISTANT, content="의사와 상의하세요.")

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 가이드 대체 항목 '진료 준비에 추가' → pharmacy
            g_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={
                    "source": "button",
                    "guide_id": guide.id,
                    "prescription_item_id": item.id,
                    "question_text": "타이레놀정500밀리그램 주의사항을 확인하고 싶어요.",
                },
            )
            assert g_res.status_code == status.HTTP_201_CREATED
            g_body = g_res.json()
            assert g_body["reason"] == "verify_failed"
            assert g_body["target"] == "pharmacy"
            assert g_body["drug_name"] == "타이레놀정500밀리그램"
            assert g_body["hospital_name"] == "다올내과의원"

            # 챗봇 처방 변경 질문 '진료 준비에 추가' → hospital
            c_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={
                    "source": "button",
                    "chat_message_id": message.id,
                    "question_text": "약 복용 횟수를 하루 2회로 줄여도 될까요?",
                },
            )
            assert c_res.status_code == status.HTTP_201_CREATED
            assert c_res.json()["reason"] == "chat_out_of_scope"
            assert c_res.json()["target"] == "hospital"

            # 자동/버튼 질문 문구 수정 시도는 422
            edit_btn_res = await client.patch(
                f"/api/v1/visit-questions/{g_body['id']}",
                headers=self._auth_headers(self.user),
                json={"question_text": "임의 수정 시도"},
            )
            assert edit_btn_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

            # 공백만 입력 시 422
            blank_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"question_text": "   "},
            )
            assert blank_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    async def test_visit_question_auto_hooks_dedup_resolve_and_prescription_delete(self) -> None:
        prescription = await Prescription.create(
            user=self.user, source=PrescriptionSource.MANUAL, hospital_name="행복약국"
        )
        item = await PrescriptionItem.create(
            prescription=prescription,
            drug_name_raw="메트포르민정",
            dose_text="1정",
            times_per_day=3,
            start_date=date(2026, 12, 14),
            total_days=7,
        )

        # 1. 자동 추가 + 같은 이유·같은 약 중복 호출 시 1건 유지
        q1 = await add_auto_question(
            None,
            user_id=self.user.id,
            reason=QuestionReason.ROUTINE_CONFLICT,
            prescription_id=prescription.id,
            prescription_item_id=item.id,
            drug_name="메트포르민정",
            context_detail="1일 3회 식후",
        )
        q1_dup = await add_auto_question(
            None,
            user_id=self.user.id,
            reason=QuestionReason.ROUTINE_CONFLICT,
            prescription_id=prescription.id,
            prescription_item_id=item.id,
            drug_name="메트포르민정",
            context_detail="1일 3회 식후",
        )
        assert q1.id == q1_dup.id
        assert q1.target == QuestionTarget.PHARMACY
        assert "메트포르민정" in q1.question_text

        # 2. 원인 해소 시 삭제하지 않고 resolved_at 기록
        resolved_count = await resolve_questions_for_item(
            None,
            user_id=self.user.id,
            prescription_item_id=item.id,
            reasons=[QuestionReason.ROUTINE_CONFLICT],
        )
        assert resolved_count == 1
        await q1.refresh_from_db()
        assert q1.resolved_at is not None

        # 3. 처방 삭제 시 '물어봤어요(is_asked=False)' 자동 질문만 삭제, is_asked=True·button 질문은 유지
        unasked_auto = await add_auto_question(
            None,
            user_id=self.user.id,
            reason=QuestionReason.DUR_WARNING,
            prescription_id=prescription.id,
            prescription_item_id=item.id,
            drug_name="메트포르민정",
        )
        q1.is_asked = True
        await q1.save(update_fields=["is_asked"])

        button_q = await VisitQuestion.create(
            user_id=self.user.id,
            prescription_id=prescription.id,
            prescription_item_id=item.id,
            source=QuestionSource.BUTTON,
            reason=QuestionReason.VERIFY_FAILED,
            question_text="메트포르민정 주의사항 확인",
            target=QuestionTarget.PHARMACY,
        )

        deleted_count = await delete_unasked_auto_questions_for_prescription(
            None, user_id=self.user.id, prescription_id=prescription.id
        )
        assert deleted_count == 1
        assert not await VisitQuestion.filter(id=unasked_auto.id).exists()
        assert await VisitQuestion.filter(id=q1.id).exists()
        assert await VisitQuestion.filter(id=button_q.id).exists()
