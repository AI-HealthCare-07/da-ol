# 백엔드 코드 컨벤션

> FastAPI + Tortoise ORM 백엔드(`app/`)에서 지키는 규칙입니다. 기준은 `CLAUDE.md`가 불러오는 [`AGENTS.md`](../AGENTS.md)이고, 이 문서는 그중 백엔드 코드에 해당하는 내용을 코드 리뷰(사람·CodeRabbit)에서 바로 쓸 수 있게 모은 것입니다.
> `AGENTS.md`와 이 문서가 다르면 `AGENTS.md`가 기준입니다.

## 1. 폴더와 역할

| 폴더 | 하는 일 |
| --- | --- |
| `app/apis/v1/` | 라우터. 요청을 받아 서비스를 부르고, 서비스 예외를 `AppError`로 바꿔 응답합니다. 새 라우터는 `app/apis/v1/__init__.py`에 등록합니다. |
| `app/dtos/` | 요청·응답 모양(Pydantic). 이름은 `...Request`, `...Response`로 끝납니다. |
| `app/services/` | 업무 로직. 실패는 기능별 예외(`PrescriptionValidationError` 등)로 알리고 HTTP를 모릅니다. |
| `app/repositories/` | DB 조회를 모아 두는 곳. |
| `app/models/` | Tortoise 모델. 새 모델은 `app/core/db/databases.py`의 `TORTOISE_APP_MODELS`에 추가합니다. |
| `app/core/` | 공용 코드(설정, 에러 형식, 암호화, LLM 호출 모듈 등). |
| `app/tests/기능이름/` | 기능별 pytest. 가짜 객체는 같은 폴더의 `fakes.py`. 공용 코드 테스트는 `app/tests/core/`. |

- 기능 이름은 `auth`, `user`, `scan`, `prescription`, `guide`, `chat`, `drug`로 통일하고, 테스트 폴더와 프론트 `pages` 슬라이스 이름을 여기에 맞춥니다.

## 2. API 규칙 (명세서 1장)

1. 주소는 `/api/v1/` + 복수형 명사, 칸 이름은 snake_case, 시각은 KST입니다.
2. 성공 응답은 감싸지 않고 그대로 내려줍니다.
3. 에러는 항상 `{ "code": "...", "message": "..." }`입니다. `message`는 화면에 그대로 띄울 한국어 문장이고, 입력 오류는 `fields`에 칸별 사유를 담습니다.
4. 에러 코드는 글자로 직접 쓰지 않고 `app/core/exceptions.py`의 `ErrorCode`에서 꺼내 씁니다.
5. **다른 회원의 데이터 요청은 403이 아니라 404**로 응답합니다(데이터가 있는지조차 숨김).
6. 새 API는 `Depends(get_request_user)`를 씁니다. 예외 API(`/auth/*`, `GET /users/me`, `POST /users/me/profile`)만 `get_logged_in_user`를 씁니다.
7. API 모양을 바꾸면 코드보다 **API 명세서를 먼저** 고치고, 그 섹션 담당자에게 확인받습니다.

## 3. DB

1. 칸·테이블 변경은 **새 마이그레이션 파일로만** 합니다(`uv run aerich migrate --name 설명`).
2. 이미 있는 마이그레이션 파일(`0_..._init.py` 등)은 고치지 않습니다. 번호가 겹치면 나중에 머지되는 쪽이 다시 생성합니다.
3. 1차 테이블을 바꾸면 `daol_erd_phase1.dbml`·`daol_erd_phase2.dbml`·`daol_erd.dbml`을 **모두** 고칩니다. 2차는 `daol_erd_phase2.dbml`과 `daol_erd.dbml`, 3차는 `daol_erd.dbml`만 고칩니다.
4. 여러 행을 함께 만들거나 바꿀 때는 `in_transaction()` 안에서 처리해, 실패하면 모두 취소되게 합니다.
5. ERD에서 '암호화'로 표시된 칸은 `app/core/crypto.py`의 `encrypt_text`/`decrypt_text`로 저장·읽기합니다.

## 4. 의료 정보 안전 (가장 중요)

1. 가이드·챗봇·예시 값·시드 데이터에 **처방에 없는 약**을 넣지 않습니다.
2. **복용 중단·용량 변경 권유**, 진단·처방처럼 읽히는 표현을 만들지 않습니다.
3. 약 정보는 `drugs` 테이블(식약처 공공데이터)과 RAG 근거에서만 가져옵니다. LLM이 알고 있는 지식으로 효능·주의사항을 지어내지 않습니다.
4. 가이드에는 출처와 면책 문구를 반드시 넣고, `verify_guide()`를 통과한 것만 저장·표시합니다.
5. 챗봇은 응급 안내를 AI 답변보다 먼저 보여 주고, 처방 변경 질문에는 답하지 않습니다.
6. 회원이 확인하기 전에는 처방을 저장하거나 시간표를 계산하지 않습니다.
7. 복용 시각 계산·복용 조건 변환은 **규칙 기반**입니다. LLM은 문서 구조화·가이드 문장·챗봇 답변에만 씁니다.

## 5. 개인정보·보안

1. OCR 줄은 `mask_lines()`, 챗봇 질문은 `mask_text()`를 거친 뒤에만 저장하거나 LLM에 보냅니다.
2. 로그에는 개인정보(처방 내용, 질문 원문, OCR 글자)를 남기지 않습니다. 에러는 종류 이름만 남깁니다.
   ```python
   logger.warning("scan retry failed: reason=%s error=%s", fail.value, type(e).__name__)
   ```
3. API 키·비밀번호·`.env`·실제 처방전 이미지는 커밋하지 않습니다. 키 이름은 `envs/example.*.env`를 봅니다.

## 6. LLM·외부 API

1. Claude 호출은 `app/core/llm/`의 공용 모듈(`LlmClient`)을 거칩니다. 직접 SDK를 부르지 않습니다.
2. 프롬프트는 `app/core/llm/prompts/{kind}_{version}.md` 파일로 두고, 본문을 바꿀 때는 새 버전 파일을 만듭니다.
3. 개발 모델은 `claude-haiku-5-5`이고, `temperature`는 보내지 않습니다(ARCHITECTURE D7).
4. 테스트에서 CLOVA·Claude·OpenAI·카카오를 **실제로 부르지 않습니다.** `fakes.py`나 저장해 둔 응답(fixture)을 씁니다.

## 7. 코드 스타일

1. Python 3.13. 포맷과 린트는 Ruff가 기준입니다(줄 길이 120, 큰따옴표). 직접 맞추지 말고 `./scripts/ci/code_formatting.sh`를 돌립니다.
2. 함수 인자와 반환값에는 타입을 적습니다. 의존성 주입은 `Annotated[User, Depends(...)]` 형태로 씁니다.
3. 모듈 맨 위 docstring에 무엇을 하는 파일인지, 명세서 몇 장인지, 담당자가 누구인지 적습니다.
4. 서비스 예외를 라우터에서 바꿀 때는 원래 예외를 숨기려면 `from None`을 붙입니다.
5. 패키지는 `uv add --group app`(AI 워커는 `ai`, 개발 도구는 `dev`)으로 추가합니다. pip를 직접 쓰지 않습니다.

## 8. 테스트

1. 기능을 추가·수정하면 `app/tests/기능이름/`에 pytest를 함께 추가합니다. 파일 이름은 `test_*.py`, API 테스트는 `test_*_api.py`.
2. API 테스트에서 회원은 `User.create(..., is_profile_completed=True)`로 만들고, 추가 정보 입력 전 흐름을 볼 때만 뺍니다.
3. 꼭 넣을 경우: 정상 응답, 입력 오류(`fields`), 다른 회원 데이터 404, 로그인 안 됨 401.
4. PR 전에 `./scripts/ci/run_test.sh`(DB 컨테이너 필요)와 Ruff를 통과시킵니다. CI도 같은 것을 확인합니다.
