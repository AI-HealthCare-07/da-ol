import pytest

import app.services.scan_service as sp


@pytest.fixture(autouse=True)
def no_ocr_retry_delay(monkeypatch):
    """OCR 재시도 전 기다림(1초)을 scan 테스트에서는 뺍니다. 기다림 자체는 test_scan_ocr_limit.py에서 따로 봅니다."""
    monkeypatch.setattr(sp, "OCR_RETRY_DELAY_SEC", 0)
