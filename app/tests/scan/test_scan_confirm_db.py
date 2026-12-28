"""확정(confirm_scan)을 실제 ScanRepository·create_prescription으로 돌리는 DB 테스트.
conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함)."""

from fastapi import BackgroundTasks
from tortoise import timezone
from tortoise.contrib.test import TestCase

import app.services.scan_service as sp
from app.core.exceptions import AppError, ErrorCode
from app.dtos.scan import ConfirmRequest, DocType, DocumentStatus
from app.models.documents import MedicalDocument
from app.models.prescriptions import Prescription
from app.models.users import User
from app.repositories.scan_contracts import ScanStateError
from app.repositories.scan_repository import NewPage, ScanRepository
from app.services.prescription_service import create_prescription
from app.tests.scan.fakes import FakeCatalog, FakeFiles, FakeInstructions, FakeLlm, FakeOcr

START_DATE = "2026-11-20"


def confirm_request() -> ConfirmRequest:
    """약 1건(매칭 없는 약, drug_id=None)·끼니 3회 — drugs 시드 없이 저장되는 OCR 확정 본문"""
    return ConfirmRequest.model_validate(
        {
            "hospital_name": "가상내과의원",
            "prescribed_date": START_DATE,
            "drugs": [
                {
                    "line_no": 1,
                    "drug_id": None,
                    "drug_name": "가상정5mg",
                    "raw_text": "가상정5mg 1 3 5 식후30분",
                    "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
                    "times_per_day": 3,
                    "total_days": 5,
                    "instruction_text": "식후30분",
                    "dosage": {
                        "parsed_by": "rule",
                        "as_needed": False,
                        "doses": [
                            {"dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30},
                            {"dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30},
                            {"dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30},
                        ],
                        "cycle": {"type": "daily", "start_date": START_DATE},
                    },
                }
            ],
        }
    )


class ScanConfirmDbTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-scan-confirm", nickname="확정테스터")
        self.repo = ScanRepository()
        self.files = FakeFiles()
        self.deps = sp.Deps(
            repo=self.repo,
            ocr=FakeOcr(),
            llm=FakeLlm(()),
            catalog=FakeCatalog(),
            instructions=FakeInstructions(),
            files=self.files,
            now=timezone.now,
        )

    async def make_ocr_done_scan(self) -> int:
        page = NewPage(
            page_no=1, original_name="p1.png", mime_type="image/png", file_size_bytes=100,
            file_hash="0" * 64, file_path="scans/1.png", image_path="scans/1.png", source_page_no=1,
        )  # fmt: skip
        doc = await self.repo.create_scan(self.user.id, DocType.PRESCRIPTION, timezone.now(), [page])
        await self.repo.save_masked_lines(doc.scan_id, [{"page_no": 1, "line_idx": 0, "words": [["가상정5mg", 0.95]]}])
        await self.repo.finish_ocr_done(doc.scan_id, {"masked": True, "drugs": [{"line_no": 1}]})
        return doc.scan_id

    async def confirm(self, scan_id: int):
        return await sp.confirm_scan(
            self.deps, scan_id, self.user.id, confirm_request(), create_prescription, background_tasks=BackgroundTasks()
        )

    async def test_confirm_clears_scan_text_and_links_prescription(self):
        scan_id = await self.make_ocr_done_scan()

        resp = await self.confirm(scan_id)

        row = await MedicalDocument.get(id=scan_id)
        assert row.status == DocumentStatus.CONFIRMED.value
        assert row.parsed_result is None and row.masked_lines is None  # NFR-004
        prescriptions = await Prescription.filter(document_id=scan_id)
        assert len(prescriptions) == 1 and resp.prescription_id == prescriptions[0].id
        assert resp.scan_id == scan_id and resp.status == DocumentStatus.CONFIRMED
        assert self.files.deleted == [scan_id]  # 커밋 뒤 원본 삭제

    async def test_confirm_unknown_drug_rolls_back(self):
        """drugs에 없는 drug_id → DRUG_NOT_FOUND. 문서·인식 결과·원본은 그대로(되돌려짐)"""
        scan_id = await self.make_ocr_done_scan()
        body = confirm_request()
        body.drugs[0].drug_id = 999999

        with self.assertRaises(AppError) as e:
            await sp.confirm_scan(
                self.deps, scan_id, self.user.id, body, create_prescription, background_tasks=BackgroundTasks()
            )

        assert (e.exception.status_code, e.exception.code) == (422, ErrorCode.DRUG_NOT_FOUND)
        row = await MedicalDocument.get(id=scan_id)
        assert row.status == DocumentStatus.OCR_DONE.value
        assert row.parsed_result is not None and row.masked_lines is not None
        assert await Prescription.filter(document_id=scan_id).count() == 0
        assert self.files.deleted == []

    async def test_confirm_twice_creates_one_prescription(self):
        scan_id = await self.make_ocr_done_scan()
        await self.confirm(scan_id)

        with self.assertRaises(ScanStateError) as e:
            await self.confirm(scan_id)

        assert e.exception.code == ErrorCode.DOCUMENT_ALREADY_CONFIRMED
        assert await Prescription.filter(document_id=scan_id).count() == 1
