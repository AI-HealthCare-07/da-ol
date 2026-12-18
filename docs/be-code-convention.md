# 백엔드 코드 컨벤션

> FastAPI + Tortoise ORM 백엔드(`app/`)의 코드 규칙입니다. **코드를 짜기 전에(사람·AI) 읽고, 리뷰할 때(사람·CodeRabbit)도 같은 기준으로 봅니다.** 누가 짜도 같은 모양의 코드가 나오게 하는 것이 목적입니다.
> 의료 안전·레포 보안처럼 꼭 지킬 규칙은 [`AGENTS.md`](../AGENTS.md)에 있고, 여기에는 같은 내용을 다시 적지 않고 링크만 겁니다. `AGENTS.md`와 이 문서가 다르면 `AGENTS.md`가 기준입니다.
> 여기 적힌 규칙은 지금 `dev` 코드가 하고 있는 모양입니다(12/11 기준). 코드가 이 문서와 다르면 기능 PR에 섞지 말고 따로 PR로 맞춥니다.

## 1. 계층별로 하는 일과 하지 않는 일

요청은 라우터 → 서비스 → (규칙·레포지토리) → 모델 순서로 내려갑니다. 각 층은 아래 층만 부릅니다. 서비스끼리는 서로 불러도 되지만(`home`→`intake`, `prescription`→`guide` 등) **공개 함수(이름이 `_`로 시작하지 않는 것)만** 가져다 씁니다.

| 층 | 위치 | 하는 일 | 하지 않는 일 |
| --- | --- | --- | --- |
| 라우터 | `app/apis/v1/*_routers.py` | 요청 받기, `Depends`로 회원 확인, 트랜잭션 열기(`in_transaction()`), 서비스 호출, 서비스 예외를 `AppError`로 바꾸기 | 업무 판단, ORM 조회·저장 직접 하기 |
| 서비스 | `app/services/<기능>_service.py` (조회만 모은 것은 `*_query.py`) | 유스케이스 하나당 함수 하나, DB 읽기·쓰기, 실패는 기능별 예외(`IntakeNotFoundError` 등)로 알림 | `AppError`·`HTTPException`·HTTP 상태 코드 다루기 (HTTP를 모름) |
| 규칙 | `app/services/*_rules.py` | 순수 계산·검사 (DB 없이 단위 테스트 가능) | DB·파일·네트워크, `await` |
| 레포지토리 | `app/repositories/` | 여러 서비스가 같이 쓰거나 복잡한 조회(유사도 검색 등) | 업무 규칙, HTTP 에러 |
| 모델 | `app/models/` | ERD에 있는 칸. 새 모델은 `app/core/db/databases.py`의 `TORTOISE_APP_MODELS`에 추가 | ERD에 없는 칸 만들기 |
| DTO | `app/dtos/` | 요청·응답 모양(Pydantic). 이름은 `...Request`, `...Response` | 로직 |
| 공용 | `app/core/` | 설정, 에러 형식, 암호화, LLM 호출 모듈 등 | 특정 기능의 업무 로직 |

- 새 라우터는 `app/apis/v1/__init__.py`에 등록합니다.
- 계산만 하는 로직은 서비스에 두지 말고 `*_rules.py`로 빼서 DB 없이 테스트합니다(`text_rules.py`, `verify_rules.py` 참고).
- `auth`(`kakao_oauth.py` 포함)·`user`·`prescription` 서비스는 아직 `AppError`를 직접 올립니다(규칙을 정하기 전 코드). 새 코드는 기능별 예외를 쓰고, 이 세 곳은 따로 PR로 맞춥니다.
- 트랜잭션은 라우터가 여는 것이 기본입니다. 서비스가 직접 여는 것은 두 경우만 허용합니다: ① 라우터 없이 도는 작업(`scan_service`의 백그라운드 인식), ② 서비스 안에서 실패를 잡아 다시 시도해야 하는 곳(`auth_service._create_user`의 닉네임 중복 재시도).
- 지금 코드와 다른 곳(따로 PR로 맞춤): `auth_service` 90줄·`user_service`·`dose_condition_service`가 트랜잭션을 직접 열고, `guide_query`가 `guide_service._change_status`(비공개)를 가져다 씁니다.
- 레포지토리는 필요할 때만 만듭니다. 한 서비스에서만 쓰는 단순 조회는 서비스에서 바로 합니다.
- 테스트는 `app/tests/기능이름/`, 가짜 객체는 같은 폴더의 `fakes.py`, 공용 코드 테스트는 `app/tests/core/`.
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

공통 규칙(처방에 없는 약 금지, 복용 중단·용량 변경 권유 금지, 출처·면책, 응급 안내, 회원 확인 전 저장 금지, `drugs` 테이블·RAG 근거만 사용, 마스킹)은 [`AGENTS.md` 7장](../AGENTS.md#7-절대-하지-않는-것)을 따릅니다. 백엔드 코드에서는 아래를 더 지킵니다.

1. 가이드는 `verify_guide()`를 통과한 것만 저장·표시합니다.
2. 복용 시각 계산·복용 조건 변환은 **규칙 기반**입니다. LLM은 문서 구조화·가이드 문장·챗봇 답변에만 씁니다.

## 5. 로깅

1. 모듈 맨 위에서 `logger = logging.getLogger(__name__)`로 만들어 씁니다. `app/`·`ai_worker/` 코드에서 `print()`를 쓰지 않습니다(`scripts/`의 사람용 출력은 예외).
2. 메시지는 `영어 사건 이름: key=value` 모양으로 씁니다.
   ```python
   logger.warning("scan retry failed: reason=%s error=%s", fail.value, type(e).__name__)
   ```
3. 레벨
   | 레벨 | 언제 |
   | --- | --- |
   | `info` | 정상 처리 결과를 남길 때 (정리 작업 건수 등) |
   | `warning` | 실패했지만 대체값·건너뛰기로 계속 갈 때 |
   | `error` | 저장된 결과가 틀렸을 수 있는 실패 (가이드 검증 단계 실패 등) |
4. **ID와 개수만** 남깁니다(`scan_id`, `guide_id`, `count`). 처방 내용·약 이름·질문 원문·OCR 글자는 남기지 않습니다.
5. 에러는 메시지 대신 **종류 이름**(`type(e).__name__`)만 남깁니다. 메시지와 스택에 개인정보가 섞일 수 있어 `logger.exception`·`exc_info=True`는 쓰지 않습니다.
   - 예외: 메시지에 개인정보가 들어가지 않게 직접 만든 예외(`VerifyError`처럼 종류 이름만 담음)는 메시지를 남겨도 됩니다.

## 6. LLM·외부 API

1. Claude 호출은 `app/core/llm/`의 공용 모듈(`LlmClient`)을 거칩니다. 직접 SDK를 부르지 않습니다.
2. 프롬프트는 `app/core/llm/prompts/{kind}_{version}.md` 파일로 두고, 본문을 바꿀 때는 새 버전 파일을 만듭니다.
3. 호출 모델은 `prompt_model()`이 프롬프트별로 정합니다. 복약 가이드는 `claude-sonnet-5-5`, 그 외는 `claude-haiku-5-5`이고, `temperature`는 보내지 않습니다(ARCHITECTURE D7).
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
