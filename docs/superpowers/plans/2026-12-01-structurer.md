# Structurer(parse_document_v1) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 가린 OCR 줄을 Claude로 구조화하는 `ClaudeStructurer`와, 가이드·챗봇도 함께 쓸 공용 LLM 모듈(`app/core/llm/`)을 만들어 `run_scan_job`이 실제 LLM으로 `ocr_done`까지 가게 합니다(#102).

**Architecture:** `app/core/llm/`에 프롬프트 등록·조회(`prompts.py`)와 `AsyncAnthropic` 래퍼(`client.py`: 동시 호출 제한, `llm_call_logs` 기록)를 둡니다. scan 쪽 `app/services/structurer.py`는 이 클라이언트를 써서 `scan_service.Structurer`를 구현합니다. `scan_service.py`에는 시그니처 변경(`user_id`)과 "OCR 줄에 없는 약 빼기"만 추가합니다.

**Tech Stack:** Python 3.13, `anthropic`(AsyncAnthropic), Tortoise ORM, pydantic, pytest(asyncio_mode=auto, DB 테스트는 `tortoise.contrib.test.TestCase`)

**Spec:** `docs/superpowers/specs/2026-12-01-structurer-design.md`

## Global Constraints

- 모델 `claude-haiku-5-5`(설정 `LLM_MODEL`), 키 이름 `ANTHROPIC_API_KEY`
- `temperature`를 API에 보내지 않음(Haiku 5.5는 기본값이 아닌 값에 400)
- Claude에는 `mask_lines()`를 거친 줄만 보냄. 가리기 전 글자는 요청·DB·로그 어디에도 남기지 않음
- `llm_call_logs`에는 `user`, `purpose`, `model`, `prompt_version`(항상 채움), `input_tokens`, `output_tokens`, `cache_read_tokens`, `latency_ms`, `success`만 남김. 프롬프트·응답 본문은 저장하지 않음
- 에러 종류는 앱 로그에 **종류 이름만**(`type(e).__name__` 또는 정해 둔 종류 문자열) 남김. 메시지·스택(`exc_info`)은 남기지 않음
- 호출 기록 저장이 실패해도 예외를 밖으로 내보내지 않음
- 프롬프트는 실행 중에 만들지 않음. 등록 스크립트로만 `prompt_versions`에 넣음
- 테스트에서 실제 Claude를 부르지 않음(가짜 객체·저장한 응답)
- 패키지는 `uv add --group app anthropic`으로 추가(pip 금지)
- PR 전 `./scripts/ci/code_formatting.sh`, `./scripts/ci/run_test.sh` 통과
- 커밋 메시지 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`

## Review Focus

1. **응답에 text 블록이 없음**(thinking 블록만 오거나 비어 있음) → 실패(`LlmCallFailed("empty")`)로 보고 기록은 `success=False`. Task 2 테스트로 고정
2. **`ANTHROPIC_API_KEY`가 비어 있음** → 첫 호출에서 알 수 없는 401이 아니라 `build_llm_client()`가 바로 `ValueError`. Task 2 테스트로 고정
3. **동시 호출 제한이 실제로 걸리는지** → `max_concurrency=1`에서 3개를 동시에 불러도 동시에 진행 중인 호출은 1개. Task 2 테스트로 고정
4. **약 이름 띄어쓰기가 줄과 다름**(`노바스크 정` vs `노바스크정`) → 공백을 무시하고 비교하므로 빠지지 않음. Task 3 테스트로 고정
5. **같은 약이 두 줄에 있음** → 둘 다 남음(합치지 않음). Task 3 테스트로 고정

---

### Task 1: 설정·패키지·프롬프트 등록

**Files:**
- Modify: `pyproject.toml`, `uv.lock` (`uv add --group app anthropic`)
- Modify: `app/core/config.py` (CLOVA 설정 아래)
- Create: `app/core/llm/__init__.py`, `app/core/llm/prompts.py`
- Create: `app/core/llm/prompts/parse_document_v1.md` (자리만. 본문은 Task 4)
- Create: `scripts/llm/register_prompts.py`
- Test: `app/tests/core/test_llm_prompts.py`
- Modify: `README.md` (설정 값, 로컬 준비에 `uv run python scripts/llm/register_prompts.py` 추가)

**Interfaces:**
- Produces:
  - 설정: `ANTHROPIC_API_KEY: str = ""`, `LLM_MODEL: str = "claude-haiku-5-5"`, `LLM_TIMEOUT_SEC: float = 25.0`, `LLM_SDK_MAX_RETRIES: int = 1`, `LLM_MAX_CONCURRENCY: int = 4`
  - `PROMPT_DIR: Path` (= `app/core/llm/prompts`)
  - `@dataclass(frozen=True) class PromptRef: kind: PromptKind; version: str` + `name` 속성 → `f"{kind.value}_{version}"` (예: `parse_document_v1`)
  - `PARSE_DOCUMENT_V1 = PromptRef(PromptKind.PARSE_DOCUMENT, "v1")`
  - `def load_prompt_text(ref: PromptRef, prompt_dir: Path = PROMPT_DIR) -> str` — `{name}.md` 읽기
  - `class PromptNotRegistered(Exception)`, `class PromptMismatch(Exception)`
  - `async def get_prompt_version_id(ref: PromptRef) -> int` — (kind, version) 행 id. 메모리에 저장. 없으면 `PromptNotRegistered`
  - `def reset_prompt_cache() -> None` (테스트용)
  - `async def register_prompts(model: str, prompt_dir: Path = PROMPT_DIR) -> list[str]` — 폴더의 `*.md`마다 파일 이름 `{kind}_{version}.md`를 나눠 행을 만들고, 새로 만든 이름 목록을 돌려줌. 같은 행이 있으면 본문·모델 비교 → 같으면 넘어가고 다르면 `PromptMismatch(name)`

- [ ] **Step 1: 실패하는 테스트 작성** (`TestCase`, 임시 폴더에 `parse_document_v1.md` 작성)
  - `test_register_creates_row`: `register_prompts("m", tmp)` → `["parse_document_v1"]`, 행의 `kind=PARSE_DOCUMENT`, `version="v1"`, `content`=파일 본문, `model="m"`
  - `test_register_same_content_is_noop`: 두 번째 호출 → `[]`, 행 1개
  - `test_register_changed_content_fails`: 파일 본문을 바꾸고 다시 호출 → `PromptMismatch`
  - `test_register_changed_model_fails`: 모델만 `"m2"` → `PromptMismatch`
  - `test_get_id_missing_raises`: 등록 전 `get_prompt_version_id(PARSE_DOCUMENT_V1)` → `PromptNotRegistered`
  - `test_get_id_after_register`: 등록 뒤 → 행 id와 같음
  - `test_unknown_kind_file_fails`: `nope_v1.md` → `ValueError`
- [ ] **Step 2: 실행해 실패 확인** — `uv run pytest app/tests/core/test_llm_prompts.py -v` → ImportError
- [ ] **Step 3: `uv add --group app anthropic`, 설정 추가, `prompts.py` 구현.** 파일 이름은 마지막 `_v`에서 나눔(`parse_document_v1` → `parse_document`, `v1`)
- [ ] **Step 4: `scripts/llm/register_prompts.py`** — Tortoise를 `TORTOISE_ORM`으로 열고 `register_prompts(config.LLM_MODEL)` 실행, 만든 이름을 출력. `PromptMismatch`면 이름과 "새 버전 파일을 만드세요"를 출력하고 종료 코드 1
- [ ] **Step 5: 실행해 통과 확인** — 같은 명령 → PASS
- [ ] **Step 6: README 갱신 후 커밋** — `git commit -m "feat: LLM 설정과 프롬프트 등록 (#102)"`

### Task 2: 공용 LLM 클라이언트

**Files:**
- Create: `app/core/llm/client.py`
- Create: `app/tests/core/fakes.py` (`FakeAnthropic`)
- Test: `app/tests/core/test_llm_client.py`
- Modify: `ARCHITECTURE.md` D7 (공용 모듈 위치, temperature를 보내지 않는 이유, 에러 종류는 로그에만, 프롬프트는 등록 스크립트로)

**Interfaces:**
- Consumes: `PromptRef`, `load_prompt_text`, `get_prompt_version_id` (Task 1), `LlmCallLog`, `LlmPurpose`
- Produces:
  - `class LlmCallFailed(Exception)` — `kind: str` (`"refusal"`, `"max_tokens"`, `"empty"`, `"api"`, `"prompt"`)
  - `class LlmClient`
    - `__init__(self, anthropic: AsyncAnthropic, *, model: str, max_concurrency: int)`
    - `async def complete(self, *, purpose: LlmPurpose, prompt: PromptRef, user_content: str, user_id: int | None, max_tokens: int, json_schema: dict | None = None, effort: str = "low") -> str`
      - 시스템 = `load_prompt_text(prompt)`, 요청 `output_config={"effort": effort}`(+ `json_schema`가 있으면 `"format": {"type": "json_schema", "schema": json_schema}`). `temperature`·`thinking`은 넣지 않음
      - 돌려주는 값 = text 블록들을 이어 붙인 글자
      - `stop_reason`이 `refusal`/`max_tokens`이거나 text가 비면 `LlmCallFailed`. `anthropic.APIError` 계열은 `LlmCallFailed("api")`로 바꿔 냄(`from None`). `PromptNotRegistered`는 `LlmCallFailed("prompt")`
      - `finally`에서 `LlmCallLog` 한 행 저장(응답이 없으면 토큰 0). 저장 실패는 `logger.warning(... error=종류 이름)`만
      - 실패하면 `logger.warning("llm call failed: purpose=%s kind=%s", ...)`
      - `prompt_versions.model`과 `self.model`이 다르면 경고 로그(한 번이면 충분)
  - `def build_llm_client() -> LlmClient` — 설정으로 `AsyncAnthropic(api_key=..., timeout=LLM_TIMEOUT_SEC, max_retries=LLM_SDK_MAX_RETRIES)`. 키가 비면 `ValueError`
- `FakeAnthropic`: `.messages.create(**kwargs)`(async)가 kwargs를 `calls`에 쌓고, 준비한 응답을 차례로 돌려주거나 예외를 냄. 응답은 `SimpleNamespace(content=[...], stop_reason=..., usage=SimpleNamespace(input_tokens, output_tokens, cache_read_input_tokens))`. 동시 진행 수를 세는 `max_in_flight`와 지연 옵션

- [ ] **Step 1: 실패하는 테스트 작성** (`TestCase`, 각 테스트 전에 `register_prompts`로 `parse_document_v1` 등록, `reset_prompt_cache()`)
  - `test_success_returns_text_and_logs`: 반환 = 응답 글자. 기록 1행, `success=True`, `purpose=PARSE`, `prompt_version_id`=등록 id, 토큰 = 응답 usage, `user_id`=넘긴 값, `latency_ms >= 0`
  - `test_request_has_no_temperature_and_has_schema`: `calls[0]`에 `"temperature"` 없음, `model="claude-haiku-5-5"`, `output_config["format"]["schema"]`=넘긴 스키마, `output_config["effort"]=="low"`, `system`=파일 본문
  - `test_refusal_fails_and_logs`: `stop_reason="refusal"` → `LlmCallFailed`, `kind=="refusal"`, 기록 `success=False`이고 토큰은 응답 값
  - `test_max_tokens_fails`: → `kind=="max_tokens"`
  - `test_thinking_only_response_fails`: content가 thinking 블록뿐 → `kind=="empty"` (Review Focus 1)
  - `test_api_error_fails_with_zero_tokens`: `anthropic.APIConnectionError` → `kind=="api"`, 기록 토큰 0, `__cause__ is None`
  - `test_unregistered_prompt_fails`: 등록 안 함 → `kind=="prompt"`, API 호출 0회
  - `test_log_save_failure_is_swallowed`: `LlmCallLog.create`를 예외로 바꿔도 반환은 정상
  - `test_concurrency_limit`: `max_concurrency=1`, 지연 있는 가짜로 `gather` 3개 → `max_in_flight == 1` (Review Focus 3)
  - `test_build_without_key_raises`: `config.ANTHROPIC_API_KEY=""` → `build_llm_client()`가 `ValueError` (Review Focus 2)
  - `test_failure_log_has_no_content`(caplog): 실패 로그에 사용자 메시지 글자가 없음
- [ ] **Step 2: 실행해 실패 확인** — `uv run pytest app/tests/core/test_llm_client.py -v` → ImportError
- [ ] **Step 3: `client.py` 구현**
- [ ] **Step 4: 실행해 통과 확인** — 같은 명령 → PASS
- [ ] **Step 5: ARCHITECTURE.md D7 갱신 후 커밋** — `git commit -m "feat: 공용 LLM 클라이언트(동시 호출 제한·호출 기록) (#102)"`

### Task 3: scan_service — user_id 전달, OCR 줄에 없는 약 빼기

**Files:**
- Modify: `app/services/scan_service.py` (`Structurer` 218-220, `run_scan_job` 514-528, 새 순수 함수는 `parse_llm_output` 근처)
- Modify: `app/tests/scan/fakes.py` (`FakeLlm.structure`에 `*, user_id`, `seen_user_ids` 기록)
- Test: `app/tests/scan/test_scan_service.py`

**Interfaces:**
- Produces:
  - `Structurer.structure(self, numbered_lines: list[str], doc_type: DocType, *, user_id: int | None) -> str` (`None`은 Task 5 스크립트처럼 회원이 없는 호출용. `run_scan_job`은 항상 `doc.user_id`)
  - `def drop_drugs_not_in_lines(doc: LlmDocument, lines: list[OcrLine]) -> tuple[LlmDocument, int]` — (남은 문서, 뺀 개수). 뺄 조건: `line_ref`가 `lines`의 `ref`에 없음, 또는 `_norm(drug_name)`이 그 줄의 `_norm(text)` 안에 없음. 순서 유지
- `run_scan_job` 바뀌는 흐름: `structure(numbered, doc.doc_type, user_id=doc.user_id)` → `parse_llm_output` → `drop_drugs_not_in_lines` → 뺀 개수가 있으면 `logger.info("dropped drugs not in ocr lines: scan_id=%s count=%s", ...)` → 남은 약이 0개면 `NO_DRUG_FOUND` → `assemble_parsed_result(남은 문서, ...)`. 빠진 약의 `line_ref`는 남은 문서에 없으므로 `assemble_parsed_result`의 `linked_refs`에서 자연히 빠짐(빠진 약 알림 후보로 남음)

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_drop_unknown_line_ref`: `line_ref="p9-l99"` 약 → 빠짐, count 1
  - `test_drop_name_not_in_line`: 줄 `"[p1-l3] 노바스크정 5mg 1 1 30"`, 약 이름 `"아스피린정"` → 빠짐
  - `test_keep_name_with_different_spacing`: 줄 `"노바스크 정 5mg"`, 이름 `"노바스크정"` → 남음 (Review Focus 4)
  - `test_keep_same_drug_on_two_lines`: 같은 이름, 다른 두 줄 → 둘 다 남음 (Review Focus 5)
  - `test_job_all_dropped_is_no_drug_found`: `make_deps` + 모든 약이 없는 줄을 가리키는 LLM 응답 → `finish_ocr_failed(..., NO_DRUG_FOUND)`
  - `test_job_passes_user_id`: `run_scan_job` 뒤 `FakeLlm.seen_user_ids == [doc.user_id]`
  - `test_job_dropped_drug_line_can_be_missing_candidate`: 빠진 약의 줄에 `FakeCatalog`가 아는 약 이름이 있으면 `parsed_result["possibly_missing"]`에 그 줄이 들어감(`find_possibly_missing_drugs`의 기존 조건에 맞는 fixture 사용)
- [ ] **Step 2: 실행해 실패 확인** — `uv run pytest app/tests/scan/test_scan_service.py -v` → 새 테스트 FAIL
- [ ] **Step 3: Protocol·`FakeLlm`·`drop_drugs_not_in_lines`·`run_scan_job` 수정**
- [ ] **Step 4: scan 테스트 전체 통과 확인** — `uv run pytest app/tests/scan -v` → PASS (`test_scan_repository.py`의 `FakeLlm` 사용 포함)
- [ ] **Step 5: 커밋** — `git commit -m "feat: OCR 줄에 없는 약 빼기, Structurer에 user_id 전달 (#102)"`

### Task 4: ClaudeStructurer와 parse_document_v1 프롬프트

**Files:**
- Create: `app/services/structurer.py`
- Modify: `app/core/llm/prompts/parse_document_v1.md` (본문)
- Test: `app/tests/scan/test_structurer.py`

**Interfaces:**
- Consumes: `LlmClient.complete`, `PARSE_DOCUMENT_V1` (Task 1·2), `LlmDocument`, `DocType`
- Produces:
  - `STRUCTURE_MAX_TOKENS = 4096`
  - `def llm_document_schema() -> dict` — `LlmDocument` JSON 스키마. 모든 object에 `additionalProperties: false`, 모든 속성을 `required`에 넣음(없는 값은 `null` 허용)
  - `def build_user_content(numbered_lines: list[str], doc_type: DocType) -> str` — 첫 줄 `문서 종류: {doc_type.value}`, 빈 줄, 이어서 `numbered_lines`를 한 줄씩
  - `class ClaudeStructurer` — `__init__(self, client: LlmClient)`, `async def structure(self, numbered_lines, doc_type, *, user_id) -> str` → `client.complete(purpose=LlmPurpose.PARSE, prompt=PARSE_DOCUMENT_V1, user_content=build_user_content(...), user_id=user_id, max_tokens=STRUCTURE_MAX_TOKENS, json_schema=llm_document_schema())`
- 프롬프트 본문에 반드시 들어갈 지시(설계 4-5): 줄에 적힌 글자만 옮기고 없는 값은 `null` / 약 이름·숫자를 추측하거나 고치지 않음 / 약마다 원문 줄 번호 `line_ref`(`p1-l3` 형식, 대괄호 없이) / 같은 약이 두 줄이면 두 개 / 먹는 약이 아닌 줄도 옮김 / `[이름]` 같은 가린 토큰은 그대로 두고 복원하지 않음 / 처방일은 `YYYY-MM-DD`

- [ ] **Step 1: 실패하는 테스트 작성** (가짜 `LlmClient`: `complete` kwargs 기록 후 준비한 글자 반환)
  - `test_structure_calls_client_with_parse_prompt`: `purpose=PARSE`, `prompt=PARSE_DOCUMENT_V1`, `user_id`=넘긴 값, `max_tokens=4096`
  - `test_user_content_format`: `build_user_content(["[p1-l0] 가", "[p1-l1] 나"], DocType.PRESCRIPTION)` == `"문서 종류: prescription\n\n[p1-l0] 가\n[p1-l1] 나"`
  - `test_schema_is_strict`: 스키마(및 `$defs` 안)의 모든 object가 `additionalProperties is False`, `drugs` 항목의 `required`에 `line_ref`·`drug_name` 포함
  - `test_masked_lines_only_sent`: `fixtures/clova/real/case11.json` → `parse_clova_response` → `mask_lines` → `numbered` 생성 → 보낸 `user_content`에 `"김다올"` 없음 (case12는 연락처 숫자도 확인)
  - `test_prompt_file_has_rules`: 프롬프트 본문에 `line_ref`, `null` 포함
- [ ] **Step 2: 실행해 실패 확인** — `uv run pytest app/tests/scan/test_structurer.py -v` → ImportError
- [ ] **Step 3: `structurer.py`, 프롬프트 본문 작성**
- [ ] **Step 4: 실행해 통과 확인** — 같은 명령 → PASS
- [ ] **Step 5: 커밋** — `git commit -m "feat: ClaudeStructurer와 parse_document_v1 프롬프트 (#102)"`

### Task 5: 실제 응답 저장 스크립트와 저장 응답 테스트

**Files:**
- Create: `scripts/llm/record_structurer.py`
- Create: `app/tests/scan/fixtures/claude/README.md`, `app/tests/scan/fixtures/claude/case{04,07,10,11,12}.json` (사람이 스크립트로 생성)
- Test: `app/tests/scan/test_structurer_saved.py`
- Modify: `README.md` (스크립트 실행 방법)

**Interfaces:**
- Consumes: `build_llm_client`, `ClaudeStructurer`, `parse_clova_response`, `mask_lines`, `drop_drugs_not_in_lines`, `run_scan_job`, `make_deps` 계열 가짜(`FakeRepo`, `FakeCatalog`)
- 저장 형식: `{"case": 4, "doc_type": "prescription", "prompt": "parse_document_v1", "model": "...", "text": "<응답 글자>", "usage": {"input_tokens": n, "output_tokens": n}}`. 요청 본문은 저장하지 않음

- [ ] **Step 1: 스크립트 작성** — 인자 `--cases 4 7 10 11 12`. 케이스마다 OCR fixture → 가린 줄 → `ClaudeStructurer.structure(..., user_id=None)`로 호출(로그 행 `user`는 비움) → 위 형식으로 저장 → 이어서 가짜 저장소(OCR은 그 fixture를 돌려주는 가짜, LLM은 실제)로 `run_scan_job` 실행 후 최종 상태(`ocr_done`/실패 사유)와 뺀 약 개수 출력. 실행 전 Tortoise 연결과 프롬프트 등록 필요(README에 적음)
- [ ] **Step 2: 사람에게 실행 요청** — 키가 필요하므로 회원이 실행: `uv run python scripts/llm/record_structurer.py --cases 4 7 10 11 12`. 기대: 5건 모두 `ocr_done`, 뺀 약 0개. 뺀 약이 있으면 프롬프트를 고치고 다시 실행(프롬프트를 고치면 `_v1` 행과 달라지므로 로컬 DB의 행을 지우고 다시 등록 — 아직 배포 전이라 v1 유지)
- [ ] **Step 3: 저장 응답 테스트 작성**
  - `test_saved_response_parses[case]`: `parse_llm_output(text)`가 `LlmDocument`
  - `test_saved_response_drops_nothing[case]`: `drop_drugs_not_in_lines` 뺀 개수 0
  - `test_saved_response_expected_drugs[case]`: 남은 약 이름(공백 제거)이 `test_clova_real.py`의 `EXPECTED_DRUGS[case]`를 모두 포함
  - `test_saved_response_assembles[case]`: `assemble_parsed_result(..., catalog=FakeCatalog(), instructions=FakeInstructions())` 결과 `drugs` 개수 == 남은 약 개수
- [ ] **Step 4: 실행해 통과 확인** — `uv run pytest app/tests/scan/test_structurer_saved.py -v` → PASS
- [ ] **Step 5: fixture README(가상 데이터만 저장, 실제 처방전 응답 금지, 생성 명령) 작성 후 커밋** — `git commit -m "test: Structurer 실제 응답 저장과 재사용 테스트 (#102)"`

### Task 6: 마무리 확인

- [ ] **Step 1:** `./scripts/ci/code_formatting.sh` → 변경 없음 또는 자동 수정 후 다시 실행해 깨끗함
- [ ] **Step 2:** `./scripts/ci/run_test.sh` → 전체 PASS
- [ ] **Step 3:** 설계 문서 2장 "실패로 보는 것" 4개를 하나씩 테스트 이름과 대조(가리기 전 글자 → Task 4 `test_masked_lines_only_sent`, 없는 약 → Task 3, 본문 로그 → Task 2 `test_failure_log_has_no_content`, 기록 실패 → Task 2 `test_log_save_failure_is_swallowed`)
- [ ] **Step 4:** 남은 형식 수정이 있으면 커밋
