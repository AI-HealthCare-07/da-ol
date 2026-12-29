"""ERD v2(docs/planning/daol_erd.dbml)의 Enum 정의.

DB에는 Postgres ENUM 타입이 아니라 varchar로 저장하고(CharEnumField), 허용 값은 앱에서 검사합니다.
"""

from enum import StrEnum


# ---- 회원 ----
class UserStatus(StrEnum):
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"  # 탈퇴 즉시 비활성, 30일 후 영구 삭제


class SignupType(StrEnum):
    GENERAL = "general"
    PARTNER = "partner"  # [2차] 초대 링크로 들어온 파트너 간단 가입 (NOTI-006)
    DEMO = "demo"  # [2차] 데모 계정으로 둘러보기(USER-014). 24시간 뒤 삭제, 원본 회원은 kakao_id = demo_template


class ConsentType(StrEnum):
    TERMS = "terms"
    PRIVACY = "privacy"
    SENSITIVE_HEALTH = "sensitive_health"  # 민감정보(건강정보) 별도 동의
    KAKAO_MESSAGE = "kakao_message"  # [2차] 카카오톡 메시지 선택 동의. 1차 로그인 때는 받지 않음
    PARTNER_SHARE = "partner_share"  # [2차] 회원: 파트너에게 미복용 알림 보내기 (NOTI-006)
    PARTNER_RECEIVE = "partner_receive"  # [2차] 파트너: 미복용 알림 받기 (NOTI-006)


class Gender(StrEnum):
    # ERD는 varchar(10)만 정의. 값은 API 명세 4장 기준
    MALE = "male"
    FEMALE = "female"


class DayType(StrEnum):
    WEEKDAY = "weekday"
    WEEKEND = "weekend"
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"
    SUN = "sun"


class ConditionCode(StrEnum):
    HYPERTENSION = "hypertension"
    DIABETES = "diabetes"
    DYSLIPIDEMIA = "dyslipidemia"
    HEART = "heart"
    KIDNEY = "kidney"
    LIVER = "liver"
    OTHER = "other"


# ---- 의료 문서 · OCR ----
class DocumentType(StrEnum):
    PRESCRIPTION = "prescription"  # 처방전
    PILL_ENVELOPE = "pill_envelope"  # 약봉투


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    OCR_DONE = "ocr_done"
    OCR_FAILED = "ocr_failed"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"


class OcrStatus(StrEnum):
    # document_pages.ocr_status (ERD는 varchar(20), 값: pending / done / failed)
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class TextSource(StrEnum):
    # [2차] document_pages.text_source: 글자를 읽은 방법 (OCR-002, 12/11 회의). 1차는 모두 ocr
    OCR = "ocr"
    PDF_TEXT = "pdf_text"  # 글자가 들어 있는 전자 PDF를 OCR 없이 바로 읽음


# ---- 약 마스터 ----
class DrugDataSource(StrEnum):
    EASY_DRUG = "easy_drug"  # e약은요
    PERMIT = "permit"  # 의약품 허가정보


# ---- 처방 · 복약 ----
class PrescriptionSource(StrEnum):
    OCR = "ocr"
    MANUAL = "manual"


class PrescriptionStatus(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"


class CycleType(StrEnum):
    # [2차] REQ-MED-025
    DAILY = "daily"
    EVERY_OTHER_DAY = "every_other_day"
    WEEKLY_DAYS = "weekly_days"
    EVERY_N_WEEKS = "every_n_weeks"


class DoseConditionType(StrEnum):
    BEFORE_MEAL = "before_meal"
    AFTER_MEAL = "after_meal"
    BETWEEN_MEALS = "between_meals"  # [2차]
    EMPTY_STOMACH = "empty_stomach"  # [2차]
    BEDTIME = "bedtime"
    INTERVAL_HOURS = "interval_hours"  # [2차]
    AS_NEEDED = "as_needed"


class MealType(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"


class ParsedBy(StrEnum):
    RULE = "rule"
    LLM = "llm"  # [2차]
    USER = "user"


class TimeBasis(StrEnum):
    PRESCRIPTION = "prescription"
    OFFICIAL = "official"
    NEEDS_CHECK = "needs_check"


class ScheduleStatus(StrEnum):
    OK = "ok"
    NEEDS_CHECK = "needs_check"


class IntakeStatus(StrEnum):
    PENDING = "pending"
    TAKEN = "taken"
    MISSED = "missed"


# ---- AI 가이드 · 챗봇 · RAG ----
class RagSourceType(StrEnum):
    # rag_documents.source_type (ERD는 varchar(20))
    GUIDELINE = "guideline"  # 생활습관·질환 관리 공식 자료. 1차는 이것만
    DRUG_INFO = "drug_info"  # [1차 미사용] 약 설명


class PromptKind(StrEnum):
    GUIDE_MEDICATION = "guide_medication"
    GUIDE_LIFESTYLE = "guide_lifestyle"
    CHAT = "chat"
    PARSE_CONDITION = "parse_condition"
    PARSE_DOCUMENT = "parse_document"
    SCOPE_CLASSIFY = "scope_classify"
    VERIFY = "verify"


class GuideType(StrEnum):
    MEDICATION = "medication"
    LIFESTYLE = "lifestyle"


class GuideStatus(StrEnum):
    GENERATING = "generating"  # '가이드 만드는 중'
    VERIFYING = "verifying"  # '내용 확인 중'
    COMPLETED = "completed"  # 검증 통과
    COMPLETED_WITH_REPLACEMENTS = "completed_with_replacements"  # 일부 항목을 기본 정보로 대체 (VERI-005)
    FAILED = "failed"  # 생성·검증 실패 또는 5분 초과 → 기본 약 정보 + [다시 시도]


class AttemptType(StrEnum):
    """[2차] 가이드 시도 종류 (guide_attempts, VERI-006, 명세 6-5)."""

    INITIAL = "initial"  # 처방 확정 뒤 첫 생성
    AUTO_REGENERATE = "auto_regenerate"  # 검증 실패 재생성 (VERI-005 2차, 아직 안 씀)
    ERROR_RETRY = "error_retry"  # LLM 오류 재시도 (VERI-005 2차, 아직 안 씀)
    MANUAL_REGENERATE = "manual_regenerate"  # '다시 만들기' (GUIDE-005)
    USER_RETRY = "user_retry"  # 실패 화면 [다시 시도] (7-2)


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessageType(StrEnum):
    NORMAL = "normal"
    EMERGENCY_PHYSICAL = "emergency_physical"  # 119 안내 후 LLM 답변 이어짐
    EMERGENCY_SELF_HARM = "emergency_self_harm"  # 109 안내만, 일반 답변 없음
    OUT_OF_SCOPE = "out_of_scope"  # 범위 밖 안내


class ChatMessageStatus(StrEnum):
    STREAMING = "streaming"
    COMPLETED = "completed"
    FAILED = "failed"  # '다시 보내기' 표시, 사용량 미차감


class ChatVerifyStatus(StrEnum):
    # [2차] VERI-007
    NOT_NEEDED = "not_needed"
    PASSED = "passed"
    CORRECTED = "corrected"  # 답변 아래 정정 안내


# ---- [2차] 만족도 평가 (GUIDE-008, 명세 7-B) ----
class FeedbackTarget(StrEnum):
    GUIDE = "guide"
    CHAT_MESSAGE = "chat_message"


class FeedbackRating(StrEnum):
    HELPFUL = "helpful"  # 도움됨
    NOT_HELPFUL = "not_helpful"  # 아쉬움


class FeedbackReason(StrEnum):
    # '아쉬움'일 때만
    HARD_TERMS = "hard_terms"  # 용어가 어려움
    LACK_INFO = "lack_info"  # 정보가 부족함
    INACCURATE = "inaccurate"  # 부정확함
    ETC = "etc"  # 기타 (짧은 글 reason_text)


class LlmPurpose(StrEnum):
    GUIDE = "guide"
    CHAT = "chat"
    PARSE = "parse"
    VERIFY = "verify"
    CLASSIFY = "classify"
    EMBED = "embed"  # 앱 실행 중 임베딩(7-6 질문 검색, 6-6 근거 대조), 적재 스크립트 기록 제외(#262 리뷰)


# ---- [2차] 진료 준비 질문 목록 (MED-015, 명세 7-E) ----
class QuestionSource(StrEnum):
    AUTO = "auto"  # 시스템 자동 추가 (고정 문구)
    BUTTON = "button"  # '진료 준비에 추가' 버튼 (VERI-005, CHAT-005)
    MANUAL = "manual"  # 회원 직접 작성


class QuestionReason(StrEnum):
    ROUTINE_CONFLICT = "routine_conflict"  # MED-009 일과로 조건 불가 → 약국
    TIME_ADJUSTED = "time_adjusted"  # MED-010 조건 벗어난 시간 변경 → 약국
    DUR_WARNING = "dur_warning"  # MED-007 병용 주의·같은 성분 → 약국
    CONDITION_CHECK = "condition_check"  # MED-008 복용 조건 확인 → 약국
    VERIFY_FAILED = "verify_failed"  # VERI-005 대체된 약 정보 → 약국
    CHAT_OUT_OF_SCOPE = "chat_out_of_scope"  # CHAT-005 처방 변경·진단 질문 → 병원
    USER_WRITTEN = "user_written"  # 직접 작성 → 기본 병원


class QuestionTarget(StrEnum):
    HOSPITAL = "hospital"  # 병원에 물어볼 것
    PHARMACY = "pharmacy"  # 약국에 물어볼 것


# ---- [2차] 알림 (NOTI-002·005·006, 명세 7-G) ----
class NotificationType(StrEnum):
    DOSE = "dose"  # 본인 복약 알림. 웹 푸시(NOTI-002)·카카오톡 기록(NOTI-005)
    PARTNER_MISSED = "partner_missed"  # 30분 뒤에도 미체크 → 파트너 (NOTI-006)
    PARTNER_CHECKED = "partner_checked"  # 파트너 알림 뒤 회원이 체크 → 파트너 (NOTI-006)


class NotificationChannel(StrEnum):
    KAKAO = "kakao"  # 본인 기록 '나에게 보내기'(NOTI-005), 파트너 알림 회원 토큰 '친구에게 보내기'(NOTI-006)
    WEB_PUSH = "web_push"  # 웹 푸시 (NOTI-002)


class PartnerStatus(StrEnum):
    """[2차] 파트너 연결 상태 (ERD partner_status, NOTI-006)"""

    INVITED = "invited"  # 초대 링크 발급, 파트너 수락 전 (24시간 뒤 만료)
    ACTIVE = "active"  # 연결됨, 미복용 알림 발송
    PAUSED = "paused"  # 회원 카카오 토큰 갱신 실패·동의 철회 → '파트너 알림이 잠시 꺼졌어요'
    ENDED = "ended"  # 회원 또는 파트너가 끊음 / 새 초대로 옛 초대가 끝남


# ---- [2차] 포인트·꽃 상점 (MED-022·023, 명세 7-H) ----
class PointReason(StrEnum):
    FLOWER_COMPLETE = "flower_complete"  # 오늘 꽃이 핌 +5
    FLOWER_CANCEL = "flower_cancel"  # 받은 꽃이 짐, 받은 만큼 −
    STREAK_BONUS = "streak_bonus"  # 연속 기록 7일·30일 (MED-018 뒤)
    SHOP_PURCHASE = "shop_purchase"  # 상점 구매 −가격
    DEMO_GRANT = "demo_grant"  # 둘러보기 시작 포인트 (USER-014)
