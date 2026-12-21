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
    _encrypt_sensitive_text,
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

    async def test_visit_questions_manual_crud_encryption_and_target_move(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. 초기 빈 목록
            empty_res = await client.get("/api/v1/visit-questions", headers=self._auth_headers(self.user))
            assert empty_res.status_code == status.HTTP_200_OK
            assert empty_res.json() == {"hospital_count": 0, "pharmacy_count": 0, "questions": []}

            # 2. 직접 작성 (target 생략 시 기본 hospital, 개인정보 마스킹·암호화 확인)
            create_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"question_text": "혈압약 용량을 줄여도 될까요? 연락처는 010-1234-5678이에요."},
            )
            assert create_res.status_code == status.HTTP_201_CREATED
            created = create_res.json()
            assert created["source"] == "manual"
            assert created["reason"] == "user_written"
            assert created["target"] == "hospital"
            assert created["is_asked"] is False
            assert created["is_resolved"] is False
            assert "010-1234-5678" not in created["question_text"]
            assert "[연락처]" in created["question_text"]
            qid = created["id"]

            # DB에 암호문("v1:")으로 저장됐는지 확인
            saved_row = await VisitQuestion.get(id=qid)
            assert saved_row.question_text.startswith("v1:")

            # 3. 다른 회원은 수정·삭제 시 404 (단일 문구)
            other_patch = await client.patch(
                f"/api/v1/visit-questions/{qid}",
                headers=self._auth_headers(self.other),
                json={"is_asked": True},
            )
            assert other_patch.status_code == status.HTTP_404_NOT_FOUND
            assert other_patch.json()["message"] == "질문을 찾을 수 없어요"

            # 4. 약국으로 이동 + 물어봤어요 체크 + 답변 메모 암호화 저장 + 질문 문구 수정
            patch_res = await client.patch(
                f"/api/v1/visit-questions/{qid}",
                headers=self._auth_headers(self.user),
                json={
                    "target": "pharmacy",
                    "is_asked": True,
                    "answer_memo": "다음 진료 전까지 임의로 줄이지 말라고 하심 (문의 010-9876-5432)",
                    "question_text": "혈압약 아침 복용 후 어지러운데 조절이 필요할까요?",
                },
            )
            assert patch_res.status_code == status.HTTP_200_OK
            patched = patch_res.json()
            assert patched["target"] == "pharmacy"
            assert patched["is_asked"] is True
            assert "010-9876-5432" not in patched["answer_memo"]
            assert "[연락처]" in patched["answer_memo"]
            assert patched["question_text"] == "혈압약 아침 복용 후 어지러운데 조절이 필요할까요?"

            await saved_row.refresh_from_db()
            assert saved_row.answer_memo is not None
            assert saved_row.answer_memo.startswith("v1:")

            # 5. target 필터 조회 (hospital_count·pharmacy_count는 전체 기준)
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

    async def test_manual_question_and_memo_mask_user_name(self) -> None:
        # 회원 이름은 이름표가 없어도 가림 (#299 후속)
        await User.filter(id=self.user.id).update(name="홍길동")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"question_text": "홍길동인데 혈압약 용량을 줄여도 될까요?"},
            )
            assert created.json()["question_text"] == "[이름]인데 혈압약 용량을 줄여도 될까요?"
            patched = await client.patch(
                f"/api/v1/visit-questions/{created.json()['id']}",
                headers=self._auth_headers(self.user),
                json={"answer_memo": "홍길동 님은 그대로 드시라고 하심"},
            )
            assert patched.json()["answer_memo"] == "[이름] 님은 그대로 드시라고 하심"

    async def test_multiple_manual_questions_on_same_drug(self) -> None:
        """같은 약(prescription_item_id)에 직접 쓴 질문 두 개가 모두 저장되는지 확인."""
        prescription = await Prescription.create(
            user=self.user, source=PrescriptionSource.MANUAL, hospital_name="다올내과의원"
        )
        item = await PrescriptionItem.create(
            prescription=prescription,
            drug_name_raw="아모잘탄정",
            dose_text="1정",
            times_per_day=1,
            start_date=date(2026, 12, 14),
            total_days=30,
        )

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res1 = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"prescription_item_id": item.id, "question_text": "부작용이 있나요?"},
            )
            res2 = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"prescription_item_id": item.id, "question_text": "술 마셔도 되나요?"},
            )
            assert res1.status_code == status.HTTP_201_CREATED
            assert res2.status_code == status.HTTP_201_CREATED
            assert res1.json()["id"] != res2.json()["id"]

            list_res = await client.get("/api/v1/visit-questions", headers=self._auth_headers(self.user))
            texts = [q["question_text"] for q in list_res.json()["questions"]]
            assert set(texts) == {"부작용이 있나요?", "술 마셔도 되나요?"}

    async def test_visit_questions_button_creation_and_validation(self) -> None:
        prescription = await Prescription.create(
            user=self.user, source=PrescriptionSource.MANUAL, hospital_name="다올내과의원"
        )
        other_prescription = await Prescription.create(
            user=self.user, source=PrescriptionSource.MANUAL, hospital_name="다른의원"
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
        other_guide = await Guide.create(
            user=self.user, prescription=other_prescription, guide_type=GuideType.MEDICATION
        )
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

            # 다른 처방의 가이드와 처방 약을 함께 보내면 422 fields.guide_id
            mismatch_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={
                    "source": "button",
                    "guide_id": other_guide.id,
                    "prescription_item_id": item.id,
                    "question_text": "잘못 연결된 가이드 요청",
                },
            )
            assert mismatch_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert "guide_id" in mismatch_res.json()["fields"]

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

            # 자동/버튼 질문 문구 수정 시도는 422 fields.question_text
            edit_btn_res = await client.patch(
                f"/api/v1/visit-questions/{g_body['id']}",
                headers=self._auth_headers(self.user),
                json={"question_text": "임의 수정 시도"},
            )
            assert edit_btn_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert "question_text" in edit_btn_res.json()["fields"]

            # 공백만 입력 시 422 fields.question_text
            blank_res = await client.post(
                "/api/v1/visit-questions",
                headers=self._auth_headers(self.user),
                json={"question_text": "   "},
            )
            assert blank_res.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert "question_text" in blank_res.json()["fields"]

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

        # 1. 자동 추가 + 같은 이유·같은 약 중복 호출 시 1건 유지 (DB에는 암호화 저장)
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
        assert q1.question_text.startswith("v1:")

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
            question_text=_encrypt_sensitive_text("메트포르민정 주의사항 확인"),
            target=QuestionTarget.PHARMACY,
        )

        deleted_count = await delete_unasked_auto_questions_for_prescription(
            None, user_id=self.user.id, prescription_id=prescription.id
        )
        assert deleted_count == 1
        assert not await VisitQuestion.filter(id=unasked_auto.id).exists()
        assert await VisitQuestion.filter(id=q1.id).exists()
        assert await VisitQuestion.filter(id=button_q.id).exists()
