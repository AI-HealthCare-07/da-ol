import os
import uuid
import zoneinfo
from dataclasses import field
from enum import StrEnum
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(StrEnum):
    LOCAL = "local"
    DEV = "dev"
    PROD = "prod"


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="allow")

    ENV: Env = Env.LOCAL
    SECRET_KEY: str = f"default-secret-key{uuid.uuid4().hex}"
    TIMEZONE: zoneinfo.ZoneInfo = field(default_factory=lambda: zoneinfo.ZoneInfo("Asia/Seoul"))
    TEMPLATE_DIR: str = os.path.join(Path(__file__).resolve().parent.parent, "templates")

    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "postgres"
    DB_PASSWORD: str = "pw1234"
    DB_NAME: str = "ai_health"
    DB_CONNECT_TIMEOUT: int = 5
    DB_CONNECTION_POOL_MAXSIZE: int = 10

    # 작업 큐 (Redis + arq 워커, NFR-002, 12/9 회의 B안). compose 안에서는 서비스 이름(redis)으로 덮어씀
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379

    # 데모 계정으로 둘러보기 (REQ-USER-014). 꺼져 있으면 `POST /auth/demo`가 404
    DEMO_ENABLED: bool = False
    # 데모데이(12/30)용 스위치. true면 데모 회원 한도(전체 하루 AI 300회, 1인 직접 입력 3회·챗봇 10회, IP당 5명)를 모두 풂.
    # 챗봇은 일반 회원과 같은 하루 50회가 됨. 사진 업로드·가이드 다시 만들기 차단(403)은 그대로.
    # 12/29에 서버에서 true로 바꿈(docs/deploy.md 3장). 행사 뒤 EC2를 내리지 않고 계속 켜 두면 false로 되돌림
    DEMO_LIMITS_OFF: bool = False

    COOKIE_DOMAIN: str = "localhost"

    # DB 민감 정보 암호화 키 (AES-256, app/core/crypto.py). 32바이트 base64. 비어 있으면 앱이 시작하지 않음
    DATA_ENCRYPTION_KEY: str = ""

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30  # 명세 1장: 액세스 토큰 30분
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 14 * 24 * 60
    JWT_LEEWAY: int = 5

    # CLOVA General OCR (6장 처방 등록). 콘솔 Domain > API Gateway 연동의 Invoke URL과 Secret Key
    CLOVA_OCR_URL: str = ""
    CLOVA_OCR_SECRET: str = ""
    # 워커 프로세스 하나의 CLOVA 동시 호출 수. 개발·데모가 같은 키를 쓰고, 이 키는 동시 5건까지 성공, 넘으면 code=0025로 거절(측정 3-7)
    OCR_MAX_CONCURRENCY: int = Field(default=5, ge=1)  # 0이면 자리가 없어 모든 처방 읽기가 timeout

    # Claude API (app/core/llm). 프롬프트별 호출 모델은 prompts.prompt_model() (복약 가이드는 12/19 결정)
    ANTHROPIC_API_KEY: str = ""
    LLM_MODEL: str = "claude-haiku-5-5"  # 처방 인식·생활습관 가이드·챗봇
    # 복약 가이드. 모델을 바꾸면 medication_guide.py의 MEDICATION_EFFORT(high)도 같이 봄(12/19 측정)
    LLM_GUIDE_MEDICATION_MODEL: str = "claude-haiku-5-5"
    # 시도 한 번당 제한. 복약 가이드만 medication_guide.py의 MEDICATION_CALL_TIMEOUT_SEC를 씀
    # 처방 인식은 run_scan_job이 LLM 단계 전체를 남은 작업 시간(90초 기준)으로 끊음
    LLM_TIMEOUT_SEC: float = 25.0
    LLM_SDK_MAX_RETRIES: int = 1  # SDK 내장 재시도(429·5xx·연결 오류)
    # 프로세스 하나의 동시 호출 수. 워커 1개 + 챗봇을 부르는 API(uvicorn) 3개가 각각 써서 서버 전체 최대 40건(측정 3-7·3-9)
    LLM_MAX_CONCURRENCY: int = Field(default=10, ge=1)

    # OpenAI 임베딩 (RAG 근거 조각·질문 벡터). 운영진 키는 text-embedding-3-small만 허용(NFR-006 비고)
    OPENAI_API_KEY: str = ""
    EMBEDDING_MODEL: str = "text-embedding-3-small"

    # 웹 푸시 (명세 7-G, REQ-NOTI-002). 서버만 쓰는 비밀키와 연락처. 공개키는 프론트 VITE_VAPID_PUBLIC_KEY (만드는 법은 README)
    VAPID_PRIVATE_KEY: str = ""  # 비어 있으면 워커가 복약 푸시 보내기를 건너뜀
    VAPID_SUBJECT: str = ""  # 푸시 서버가 문제를 알릴 연락처. "mailto:..." 모양

    # 카카오 로그인 (명세 4-1). 값은 카카오 개발자 콘솔 [플랫폼 키] > REST API 키
    KAKAO_REST_API_KEY: str = ""
    KAKAO_CLIENT_SECRET: str = ""
    KAKAO_ADMIN_KEY: str = ""
    KAKAO_REDIRECT_URI: str = "http://localhost:5173/auth/kakao/callback"
    KAKAO_TIMEOUT_SECONDS: float = 5.0
    # 파트너 초대 링크·알림 버튼 주소의 앞부분 (명세 7-G, NOTI-006). 카카오 콘솔 [제품 링크 관리] > [웹 도메인]에 등록된 도메인
    FRONTEND_BASE_URL: str = "http://localhost:5173"

    # 처방전·약봉투 파일 저장소 (local / s3)
    FILE_STORE_BACKEND: str = "local"
    LOCAL_UPLOAD_DIR: str = "uploads"
    AWS_S3_BUCKET: str = ""
    AWS_S3_PREFIX: str = ""
    AWS_REGION: str = "ap-northeast-2"

    # 관리자 최근 서버 로그 조회 허용 목록 (쉼표 구분 user_id, REQ-NFR-010 확장). 비어 있으면 아무도 못 봄(fail-closed)
    ADMIN_USER_IDS: str = ""
