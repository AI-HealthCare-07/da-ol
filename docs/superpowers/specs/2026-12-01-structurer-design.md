# Structurer(parse_document_v1) 설계 — #102

- 작성: 2026-12-01, 담당 이채민(AI A)
- 관련: REQ-NFR-004(개인정보 가리기), REQ-NFR-006(LLM 비용·호출 기록), REQ-NFR-017(출력 고정), ARCHITECTURE.md D7·D8, API 명세서 6장
- 기한: 12/3(목) 통합 점검 시나리오 1(처방전 인식 → 확정)

## 1. 왜 만드나

`run_scan_job`의 ③ 약 정보 정리(`Structurer`)는 지금 Protocol만 있고 구현이 없습니다. 그래서 OCR 다음 단계에서 흐름이 멈춥니다.
가린 OCR 줄을 Claude에 보내 약 이름·용량·횟수·일수·복용법 글자를 JSON으로 받는 실제 구현을 만듭니다.
이 작업으로 `run_scan_job`이 실제 LLM을 거쳐 `ocr_done`까지 갈 수 있게 합니다.

가이드·챗봇(유정님)도 곧 Claude를 부르므로, 호출에 공통으로 필요한 부분(클라이언트, 동시 호출 제한, 호출 기록, 프롬프트 버전)은 `app/core/llm/`에 공용으로 둡니다.

## 2. 목표 / 하지 않는 것 / 실패로 보는 것

**목표**
- 가린 줄(`mask_lines()` 결과)만 Claude에 보내고, 응답을 `LlmDocument`로 받습니다.
- 모든 호출을 `llm_call_logs`에 메타 정보만으로 남깁니다. `prompt_version_id`는 항상 채웁니다.
- CI에서는 외부 API를 부르지 않고, 저장해 둔 실제 응답으로 테스트합니다.
- 가이드·챗봇이 그대로 가져다 쓸 수 있는 공용 호출 모듈을 만듭니다.

**하지 않는 것 (이번 범위 밖)**
- `POST /scans` 라우터에서 `run_scan_job`을 시작하는 연결(`scan_routers.py`, 지금 501). 별도 작업으로 하고, 이번에는 스크립트로 끝까지 도는지 확인합니다.
- 프롬프트 캐싱(NFR-006에서 2차로 정함), 배포 모델 결정(고도화 주간)
- 가이드·챗봇 코드를 공용 모듈로 옮기는 일(유정님 담당)
- `llm_call_logs`에 에러 종류 칸 추가(12/1 결정: 앱 로그에만 남김)

**실패로 보는 것 (동작하더라도 받아들일 수 없는 결과)**
- 가리기 전 글자가 Claude 요청·DB·로그 어디에든 남는 것
- OCR 줄에 없는 약이 결과에 들어가는 것(AGENTS.md 7장)
- 프롬프트·응답 본문, 약 이름·복용법 글자가 `llm_call_logs`나 앱 로그에 남는 것
- 호출 기록 저장이 실패했다고 인식 작업 전체가 실패하는 것

## 3. 제약

- 모델: 개발 중 `claude-haiku-5-5`(AGENTS.md 5장). 키 이름은 `ANTHROPIC_API_KEY`(`envs/example.*.env`에 이미 있음).
- 공식 SDK `anthropic`(async: `AsyncAnthropic`)을 씁니다. 추가는 `uv add --group app anthropic`으로 합니다.
- **Haiku 5.5는 기본값이 아닌 `temperature`를 보내면 400 에러를 냅니다.** NFR-017의 "Temperature 0.1~0.2 고정"은 이 모델에서 지킬 수 없습니다. → 4-4 참고.
- 전체 작업 제한 시간은 90초(`JOB_TIMEOUT`)이고, OCR이 페이지당 최대 10초×3회를 쓸 수 있습니다. LLM 단계는 재요청까지 합쳐 그 안에 끝나야 합니다.
- 기존 흐름은 최소한만 바꿉니다. `parse_llm_output()`, `_retry(retries=LLM_MAX_RETRY=1, fail=STRUCTURE_ERROR)`, `NO_DRUG_FOUND` 판단은 이미 `run_scan_job`에 있고, 바뀌는 곳은 4-6(시그니처)과 4-6-1(OCR 줄에 없는 약 빼기)뿐입니다.
- 에러 메시지에 처방 내용이 섞일 수 있으므로 로그에는 에러 종류 이름만 남깁니다(`scan_service.py`의 기존 방식).

## 4. 방식

### 4-1. 고려한 방식

| 방식 | 장점 | 단점 |
| --- | --- | --- |
| **A. `app/core/llm/` 공용 모듈 + scan 쪽 얇은 Structurer (선택)** | 가이드·챗봇이 같은 클라이언트·제한·기록을 씀. 호출 기록 방식이 한 곳에서 정해짐 | 유정님 리뷰가 필요해 일정이 조금 빠듯함 |
| B. scan 안에만 Structurer 구현 | 12/3 맞추기 쉬움 | 유정님이 공용 모듈을 만들면 옮겨야 하고, 그동안 호출 기록 방식이 두 가지가 됨 |
| C. 저장한 응답을 돌려주는 가짜 Structurer만 | 가장 빠름 | 완료 기준(실제 LLM으로 `ocr_done`)을 못 채움. 이슈의 '12/3 전에 어렵다면' 대안으로만 남김 |

12/1 회원 결정: **A**.

### 4-2. 구성

```
app/core/llm/
  __init__.py
  client.py        # LlmClient: AsyncAnthropic 감싸기, 동시 호출 제한, 호출 기록
  prompts.py       # 프롬프트 파일 읽기 + prompt_versions 행 가져오기/만들기
  prompts/
    parse_document_v1.md   # 시스템 프롬프트 본문
app/services/structurer.py # ClaudeStructurer: scan_service.Structurer 구현
app/tests/core/test_llm_client.py, app/tests/core/fakes.py
app/tests/scan/test_structurer.py
app/tests/scan/fixtures/claude/caseNN.json   # 저장한 실제 응답
scripts/llm/record_structurer.py             # 실제 응답 저장 + 끝까지 돌려 보기
```

### 4-3. 공용 클라이언트 (`app/core/llm/client.py`)

- 앱 전체에서 `LlmClient` 하나를 씁니다. 안에 `AsyncAnthropic` 하나와 `asyncio.Semaphore(LLM_MAX_CONCURRENCY)` 하나를 둡니다.
- 설정(`app/core/config.py`에 추가): `ANTHROPIC_API_KEY`, `LLM_MODEL="claude-haiku-5-5"`, `LLM_TIMEOUT_SEC`(시도당 25초), `LLM_SDK_MAX_RETRIES`(1), `LLM_MAX_CONCURRENCY`(4).
- 재시도: SDK 내장 재시도(429·5xx·연결 오류)를 씁니다. 형식 오류 재요청은 지금처럼 `run_scan_job`의 `_retry`가 맡습니다.
- 시간 예산(12/1 리뷰 반영): 두 재시도가 겹치면 LLM 단계만 최대 약 100초가 될 수 있습니다. 그래서 `run_scan_job`이 LLM 단계 전체(동시 호출 대기 포함)를 **남은 작업 시간**(`JOB_TIMEOUT - 경과 시간`) 안에서 끊고, 넘으면 `timeout`으로 실패합니다.
- 호출 함수 하나: 목적(`LlmPurpose`), 프롬프트 버전, 사용자 메시지, JSON 스키마(선택), `max_tokens`, `user_id`를 받아 응답 글자를 돌려줍니다.
  - JSON이 필요한 호출은 structured outputs(`output_config.format`, `json_schema`)로 형식을 보장합니다.
  - `stop_reason`이 `refusal`·`max_tokens`이면 예외를 냅니다(부르는 쪽 재요청 → `structure_error`).
  - `temperature`는 보내지 않습니다(4-4).
- **호출 기록**: 성공이든 실패든 `finally`에서 `llm_call_logs` 한 행을 남깁니다. 남기는 칸은 `user`, `purpose`, `model`, `prompt_version`(항상 채움), `input_tokens`, `output_tokens`, `cache_read_tokens`, `latency_ms`, `success`입니다. 응답을 받지 못한 실패는 토큰을 0으로 남깁니다.
  - 에러 종류는 `logger.warning("llm call failed: purpose=%s kind=%s %s", ...)`로 앱 로그에 남깁니다(12/1 결정). 남기는 것은 실패 종류(`refusal`·`max_tokens`·`empty`·`api`·`prompt`)와, API 오류일 때 오류 종류 이름·상태 코드(예: `AuthenticationError status=401`)뿐입니다. 오류 메시지 본문은 남기지 않습니다.
  - 기록 저장이 실패해도 예외를 밖으로 내보내지 않고 경고 로그만 남깁니다.

### 4-4. 프롬프트 버전 (`app/core/llm/prompts.py`)

- 본문은 `prompts/parse_document_v1.md` 파일에 두고 git으로 관리합니다.
- 등록은 API 명세서 7-7 비고("프롬프트는 코드 파일로 두고 배포할 때 `prompt_versions`에 버전을 등록")를 따릅니다. 실행 중에 행을 만들지 않습니다.
  - 등록 스크립트(`scripts/llm/register_prompts.py`, 배포·로컬 준비 때 실행)가 `prompts/` 아래 파일을 (`kind`, `version`) 행으로 넣습니다. 행이 없으면 만들고, 본문·모델이 같으면 넘어갑니다.
  - 이미 있는 행과 본문이나 모델이 다르면 **스크립트를 실패시킵니다**(같은 버전의 내용이 바뀌면 기록을 재현할 수 없음 → 새 버전 파일 `_v2`를 만들어야 함). *(만드는 사람 판단으로 정함)*
  - 실행 중에는 (`kind`, `version`)으로 id를 찾아 메모리에 둡니다. 행이 없으면 설정 오류로 보고 예외를 냅니다(→ `structure_error`). `prompt_version_id`를 비운 채로 호출하지 않습니다.
  - 기록의 `model`은 실제로 호출한 모델입니다. `prompt_versions.model`과 다르면 경고 로그를 남깁니다. *(만드는 사람 판단으로 정함)*
  - 이 스크립트는 가이드·챗봇 프롬프트도 같은 방식으로 등록할 수 있게 만듭니다. 유정님 리뷰 대상입니다.
- `prompt_versions.temperature` 칸은 기본값(0.10)을 그대로 두지만 **API에는 보내지 않습니다.** 이 차이는 `ARCHITECTURE.md` D7에 적고 유정님(NFR-017 담당)께 알립니다. NFR-017 문구를 바꿀지는 팀이 정합니다.
- `parsed_result.prompt_version`(`"parse_document_v1"`)은 지금 형식을 그대로 둡니다.

### 4-5. Structurer (`app/services/structurer.py`)

- `ClaudeStructurer(client: LlmClient)`가 `scan_service.Structurer`를 구현합니다.
- 보내는 것: 시스템 프롬프트 + 사용자 메시지(문서 종류 + `[p1-l3] 가린 줄 글자` 목록). `numbered_lines`는 `run_scan_job`이 가린 줄로만 만들기 때문에 가리기 전 글자가 들어올 길이 없습니다.
- 응답 스키마: `LlmDocument`(약 목록, 병원명, 처방일). 스키마는 `LlmDocument`에서 만들어 structured outputs에 넘깁니다.
- 프롬프트가 지시할 것(초안, 실제 fixture로 다듬음):
  - 줄에 적힌 글자만 옮기고, 없는 값은 `null`로 둡니다. 약 이름·숫자를 추측하거나 고치지 않습니다.
  - 약 한 줄마다 원문 줄 번호(`line_ref`)를 붙입니다. 같은 약이 두 줄에 나오면 두 개로 둡니다.
  - 먹는 약이 아닌 줄도 그대로 옮깁니다(먹는 약 여부는 `drugs` 매칭이 판단).
  - 가린 토큰(예: `[이름]`)은 그대로 두고 복원하지 않습니다.
- `effort`: 추출 작업이라 시작값은 `low`입니다. 저장한 테스트 처방 5건 결과가 나쁘면 올립니다.

### 4-6. Protocol 변경

`llm_call_logs.user`를 채우려면 회원 번호가 필요해서 시그니처를 바꿉니다.

```python
class Structurer(Protocol):
    async def structure(self, numbered_lines: list[str], doc_type: DocType, *, user_id: int | None) -> str: ...
```

`None`은 회원이 없는 호출(실제 응답 저장 스크립트)용입니다. `run_scan_job`은 항상 `doc.user_id`를 넘깁니다.

`run_scan_job`은 `doc.user_id`를 넘기고, `app/tests/scan/fakes.py`의 `FakeLlm`도 같이 고칩니다. API 모양은 바뀌지 않습니다.

### 4-6-1. OCR 줄에 없는 약 빼기 (12/1 회원 결정)

LLM 응답을 받은 뒤, `assemble_parsed_result`에 넘기기 전에 아래 약을 **뺍니다**.

- `line_ref`가 가린 줄 목록에 없는 약
- `line_ref`가 가리키는 줄에 `drug_name`이 없는 약. 공백을 무시하고 부분 문자열로 비교하며, `build_field`의 `text` 비교와 같은 기준입니다.
- `drug_name`이 비어 있거나 공백뿐인 약(12/1 리뷰 반영. 빈 글자는 어느 줄에나 들어 있는 것으로 판정되기 때문)

처리 규칙:
- 뺀 뒤 약이 0개이면 `NO_DRUG_FOUND`로 처리합니다. 지금 있는 `if not llm_doc.drugs` 판단을 빼기 다음으로 옮깁니다.
- 뺀 개수만 `logger.info("dropped drugs not in ocr lines: scan_id=%s count=%s")`로 남깁니다. 약 이름은 남기지 않습니다.
- 빠진 약이 실제 약이었다면 그 줄은 LLM이 고른 줄이 아니므로 빠진 약 알림(#45, `find_possibly_missing_drugs`)이 잡을 수 있습니다. 빠진 약의 `line_ref`는 `linked_refs`에서도 뺍니다.
- 이 판단은 순수 함수(예: `drop_drugs_not_in_lines(doc, lines) -> LlmDocument`)로 만들고 `app/tests/scan/`에 테스트를 둡니다.
- 알려진 한계: LLM이 OCR 오타를 고쳐 약 이름을 적으면 그 약이 빠집니다. 프롬프트에 "글자를 고치지 말 것"을 넣어 줄이고, 저장 응답 5건으로 실제로 빠지는 약이 있는지 확인합니다.

### 4-7. 테스트와 저장 응답

- `scripts/llm/record_structurer.py`: `fixtures/clova/real/caseNN.json` → `parse_clova_response` → `mask_lines` → 실제 Claude 호출 → 응답 글자와 usage를 `fixtures/claude/caseNN.json`에 저장합니다. 이어서 가짜 저장소로 `run_scan_job`을 끝까지 돌려 `ocr_done`까지 가는지 출력합니다(완료 기준 확인용, 사람이 키를 넣고 실행).
  - 테스트 처방은 모두 가상 데이터라 저장해도 됩니다. 실제 처방전 응답은 저장하지 않습니다(fixture README와 같은 규칙).
- pytest (실제 API 호출 없음):
  - `core/test_llm_client.py`: 가짜 Anthropic 객체로 성공·실패 모두 `llm_call_logs` 행이 남는지, `prompt_version_id`가 채워지는지, refusal·max_tokens를 실패로 보는지, temperature를 보내지 않는지, 기록 저장 실패를 삼키는지 확인
  - `scan/test_structurer.py`: 요청 모양, 스키마, 가린 줄만 보내는지 확인합니다.
  - `scan/test_structurer_saved.py`: 저장 응답 5건을 확인합니다.
    - `LlmDocument`로 읽히고 `assemble_parsed_result`까지 가는지
    - 요청에 가리기 전 글자(테스트 처방 속 이름·연락처)가 없는지
    - 빼기 규칙(4-6-1)으로 빠지는 약이 몇 개인지. 0개가 아니면 프롬프트를 다듬습니다
  - `scan/test_scan_service.py`: `FakeLlm` 시그니처를 맞추고, 아래 경우를 추가합니다.
    - OCR 줄에 없는 약이 빠지는지(없는 `line_ref`, 줄에 없는 이름)
    - 다 빠지면 `no_drug_found`가 되는지
    - 빠진 약의 줄이 빠진 약 알림 후보로 남는지

### 4-8. 함께 고칠 문서

| 문서 | 내용 |
| --- | --- |
| `ARCHITECTURE.md` | D7에 공용 LLM 모듈 위치, temperature를 보내지 않는 이유, 에러 종류는 로그에만 남김 |
| `README.md` | 새 설정 값, 실제 응답 저장 스크립트 실행 방법 |
| `app/tests/scan/fixtures/clova/README.md` 또는 새 `fixtures/claude/README.md` | 저장 응답 규칙 |
| `pyproject.toml`·`uv.lock` | `anthropic` 추가 |
| `README.md` 실행 방법 | 로컬 준비에 프롬프트 등록 스크립트 실행 추가 |

API 명세서·ERD는 바뀌지 않습니다.

## 5. 만드는 사람이 정할 것

- 공용 모듈 안의 함수·클래스 이름, 설정 값의 정확한 기본값(동시 호출 수, timeout)
- 스키마를 손으로 쓸지 SDK의 pydantic 지원을 쓸지(`Structurer`가 글자를 돌려주는 모양은 유지)
- 앱 시작 시 `LlmClient`를 어디서 만들지(라우터 연결 작업과 맞춤)
- 프롬프트 문장 다듬기(4-5 지시 사항은 지킴)
