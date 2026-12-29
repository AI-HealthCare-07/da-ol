# 다올 API 명세서 (1차)

> 기준 문서: 요구사항 정의서 1차 축소안(11/20) · ERD `daol_erd_phase1.dbml` · 와이어프레임(A-1 ~ F-1) · AI 파트 기획 문서 v5(AI A 채민님 / AI B 유정님)
> 자기가 구현할 API는 자기가 작성합니다. 팀장이 프론트 입장에서 전체를 리뷰하고, AI와 백엔드가 맞닿는 부분은 민정님이 리뷰합니다.
> 2·3차 API(화단·통계·상점·알림 등)는 1차가 동작한 뒤에 추가합니다.

| 담당 | 영역 | 섹션 |
| --- | --- | --- |
| 민정 | 공통 규칙 확정, 인증·회원·건강 프로필(명세), 복용 기록 / 공통 테이블 | 1, 4 |
| 설아 | 홈·내 약·처방 조회, 내 정보·건강 프로필 구현(명세는 4장), 전체 리뷰 / 프론트 배포 | 5 |
| 설아 | 처방 등록(OCR·구조화·약품 매칭), 복용 조건 확인, 가이드 검증(내부) (12/19 채민에게서) | 6 |
| 유정 | 가이드·RAG, 챗봇 / 공공데이터 `drugs` 적재 | 7 |
| 재경 | 꽃 함수, 백엔드 배포 | - |

API가 아닌 작업 분담은 3-1에 정리했습니다.

---

## 0. 함께 작업하는 방법

1. 각자 `<!-- 담당 START -->` ~ `<!-- 담당 END -->` 사이만 수정합니다. 다른 섹션은 고치지 않고 PR 댓글로 의견을 남깁니다.
2. 섹션 사이의 빈 줄과 구분선(`---`)은 지우지 않습니다. 맞붙은 줄을 두 사람이 고치면 Git 충돌이 납니다.
3. 작업 전에 `git pull origin dev`로 최신 내용을 받고, 브랜치는 `docs/api-이름`(예: `docs/api-seol`)으로 만듭니다.
4. PR 제목은 `docs: API 명세서 ○○ 작성`으로 통일합니다.
5. 다른 영역에 필요한 API가 보이면 직접 쓰지 않고, 담당자에게 말하거나 자기 섹션에 "→ ○○님 확인"이라고 적습니다.
6. 3번 목록의 **상태**도 같이 바꿉니다: `작성 전` → `작성 중` → `리뷰 요청` → `확정`
7. 공통 규칙(1번)을 바꿔야 하면 민정님께 먼저 말씀드리고, 바꾼 내용은 9번 변경 이력에 남깁니다.

---

## 1. 공통 규칙

> 11/20 민정님이 확정했습니다. 바꿀 때는 0번 7항을 따릅니다.

| 항목 | 규칙 |
| --- | --- |
| 주소 | `/api/v1/...`, 복수형 명사(`/prescriptions`, `/intakes`), 단어 연결은 하이픈(`/health-profile`) |
| 인증 | `Authorization: Bearer {access_token}`. 카카오 로그인·토큰 재발급을 제외한 모든 API에 필요합니다. 액세스 토큰 30분, 리프레시 토큰 14일 |
| 권한 | 다른 회원의 데이터에 접근하면 `403`이 아닌 `404`로 응답합니다. 데이터가 있는지 자체를 숨기기 위함입니다(REQ-NFR-003, 요구사항 정의서도 `404`로 수정) |
| 형식 | 요청·응답 모두 JSON. 필드 이름은 snake_case이며 ERD 컬럼 이름과 같게 씁니다. 단, Path와 응답의 기본키는 `id` 대신 `{대상}_id`로 씁니다(예: `intake_id`, `prescription_id`). 예외: 처방 입력(`POST /scans/{scan_id}/confirm`, `POST /prescriptions`)은 6장 모양(AI 문서 4-3 이름)을 쓰고 `create_prescription()`에서 ERD 이름으로 바꿔 저장합니다(4장 매핑표) |
| 성공 응답 | 데이터를 바로 내려주고 `success`, `data` 등으로 감싸지 않습니다 |
| 날짜·시각 | 한국 시간(KST). 날짜 `2026-11-20`, 시각 `18:30`, 일시 `2026-11-20T18:30:00+09:00` |
| 목록 | `?page=1&size=20` → `{"items": [...], "page": 1, "size": 20, "total": 57}`. 예외: 자동완성 검색(`GET /drugs`)은 `{"items": [...]}`만 돌려줍니다 |
| enum | ERD enum 값을 그대로 씁니다(예: `intake_status` = `pending / taken / missed`) |
| 파일 업로드 | `multipart/form-data`. 파일 1개 10MB, 합계 30MB, jpg·png·pdf |
| 문구 | 진단·처방처럼 읽히는 표현은 쓰지 않습니다. 예시 값도 마찬가지입니다 |

### 1-1. 에러 응답

모든 에러는 아래 형식으로 통일합니다.

```json
{ "code": "NOT_FOUND", "message": "처방을 찾을 수 없어요" }
```

- `code`: 프론트가 분기할 때 쓰는 값입니다(영문 대문자).
- `message`: 화면에 그대로 띄울 수 있는 한국어 문장입니다.

| code | HTTP | 언제 |
| --- | --- | --- |
| `UNAUTHORIZED` | 401 | 토큰이 없거나 만료됨 → 프론트가 재발급을 시도합니다 |
| `PROFILE_REQUIRED` | 403 | 추가 정보 입력 또는 필수 약관 동의 전 회원이 다른 API를 호출함 → 추가 정보 입력 화면으로 보냅니다. 예외 API: `/auth/*`, `GET /users/me`, `POST /users/me/profile`, (2차) 파트너 쪽 API 3개 `POST /partner-invites/{token}/accept`·`GET /partner-links/me`·`DELETE /partner-links/{id}`(7-G, 추가 정보 입력 전 파트너가 부름), (2차) `DELETE /users/me`(파트너 간단 가입 회원도 탈퇴할 수 있게, #356 리뷰) |
| `NOT_FOUND` | 404 | 대상이 없거나 다른 회원의 데이터. 없는 주소를 부른 경우도 같음("요청한 주소를 찾을 수 없어요") |
| `METHOD_NOT_ALLOWED` | 405 | 주소는 있는데 지원하지 않는 방식(GET·POST 등)으로 부름. 프론트 호출 실수일 때만 생김("지원하지 않는 요청 방식이에요") |
| `VALIDATION_ERROR` | 422 | 입력값 오류. 대표 `message`는 "입력한 내용을 확인해 주세요"이고, 항목별 사유는 `fields`에 `{ "필드 경로": "사유 문장" }` 형식으로 담습니다(아래 예시) |
| `RATE_LIMITED` | 429 | 호출 제한 초과(OCR·가이드·챗봇·데모 회원 제한) |
| `EXTERNAL_API_ERROR` | 502 | CLOVA OCR·LLM·공공데이터 호출 실패 |
| `INTERNAL_ERROR` | 500 | 그 외 서버 오류("잠시 후 다시 시도해 주세요"). 오류 내용은 응답에 넣지 않고 서버 로그에만 남김 |
| `ADMIN_REQUIRED` | 403 | 관리자 허용 목록(`ADMIN_USER_IDS`)에 없거나 설정이 비어 있는 회원이 관리자 API를 호출함("관리자만 볼 수 있어요"). `GET /admin/server-logs`에서 사용 |

`VALIDATION_ERROR` 예시입니다. 요청 모양이 틀린 경우(필수 칸 없음, 글자 수, 형식)는 서버 공용 핸들러가 이 모양으로 바꿔 내려줍니다(`app/core/exceptions.py`, #50).

```json
{
  "code": "VALIDATION_ERROR",
  "message": "입력한 내용을 확인해 주세요",
  "fields": {
    "birth_date": "필수 항목이에요",
    "drugs[0].dose_per_time": "형식이 맞지 않아요"
  }
}
```

- 요청 본문이 JSON으로 읽을 수 없게 깨졌으면 칸 이름은 `body`입니다(`{"body": "요청 형식이 맞지 않아요"}`). 파일 업로드(multipart) 본문이 깨져서 서버가 읽지 못하면 HTTP 상태만 400이고 응답 모양은 같습니다.
- 필드 경로: 요청 본문 기준 칸 이름을 점으로 잇고, 목록 순번은 대괄호로 씁니다(예: `drugs[1].dosage.doses[0].timing`). 순번은 보낸 목록의 순서(0부터)입니다.
- 사유 문장: 서버가 한국어로 보내고 프론트는 그대로 띄웁니다. 한 칸에 사유가 여러 개면 첫 번째만 보냅니다.
- DTO 검사에서 `raise UserMessageError("문구")`(`app/core/exceptions.py`)로 정한 문구는 `fields`에 그대로 나갑니다(예: "만 14세 이상만 가입할 수 있어요"). 회원 화면에 그대로 보이므로 회원이 읽을 문장으로 씁니다. 그 밖의 `ValueError`는 내부 문구가 보이지 않게 "형식이 맞지 않아요"로 나갑니다.
- 에러 코드는 서버 코드에서 `ErrorCode` Enum으로 씁니다(글자로 직접 쓰지 않음).

영역별 에러 코드는 각 섹션에서 추가합니다(예: `DOCUMENT_EXPIRED`).

### 1-2. 오래 걸리는 작업 (OCR · 가이드 생성)

1. 요청 API는 작업을 시작하고 바로 `202 Accepted`와 대상 ID를 돌려줍니다.
2. 프론트는 상태 조회 API를 2초 간격으로 호출합니다.
3. 상태 값은 ERD enum(`document_status`, `guide_status`)을 그대로 씁니다.
4. 최대 대기 시간과 실패 시 화면 문구는 각 API 명세에 적습니다.

### 1-3. 챗봇 답변 (스트리밍)

SSE(`text/event-stream`)로 내려줍니다. 이벤트 이름과 `data`는 백엔드 합의(전달사항 2-4)에 따라 **7-6을 기준**으로 하고, 아래는 요약입니다. 바꿀 때는 7-6을 먼저 고칩니다.

| 순서 | event | 보내는 쪽 | 언제 | data |
| --- | --- | --- | --- | --- |
| 0 | `meta` | API | 질문을 저장한 직후 | `{"user_message_id": 811, "masked_content": "..."}` |
| 1 | `emergency` | AI | 응급 표현이 있을 때, LLM보다 먼저 | `{"type": "physical" 또는 "self_harm", "call": "119" 또는 "109", "text": "..."}`. `self_harm`이거나 한도를 넘은 `physical`이면 바로 `done` |
| 1' | `out_of_scope` | AI | 답할 수 없는 질문 | `{"type": "diagnosis" / "prescription_change" / "unrelated", "text": "..."}` → 바로 `done` |
| 2 | `delta` | AI | 답변 글자 조각(여러 번) | `{"text": "지금 드시는"}` |
| 3 | `correction` | AI | 답변 검사에 걸렸을 때, 답변을 저장한 뒤 (2차, VERI-007) | `{"types": ["forbidden"], "text": "이 답변에는 처방과 다른 내용이 있을 수 있어요. 약을 바꾸거나 끊기 전에 의사·약사와 상의하세요."}`. 통과·검사 오류면 보내지 않음 |
| 4 | `sources` | AI | 답변이 끝났을 때 | `{"items": [{"drug_id": 1204, "name": "..."}]}`. 약 근거는 `drug_id`(질문·답변에 이름이 나온 복용 중인 약만), 생활 지침 근거는 `rag_document_id`(`name`은 `rag_documents.title`) |
| 5 | `done` | API | 마지막 | `{"message_id": 812, "show_profile_link": false}` |
| - | `error` | AI | 도중에 실패 | `{"code": "EXTERNAL_API_ERROR", "message": "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요"}`. `error` 뒤에는 `done`을 보내지 않고 스트림을 닫습니다. 사용량 차감 규칙은 2차(CHAT-006) |

### 1-4. 작성 양식

API 하나마다 아래 틀을 복사해서 씁니다.

````markdown
### [METHOD] /api/v1/경로
- 설명:
- 인증: 필요 / 불필요
- 관련 요구사항:
- 관련 화면:
- 관련 테이블:
- Path / Query:
- Request Body:

  ```json
  {}
  ```
- Response Body (200):

  ```json
  {}
  ```
- 에러: `CODE`(HTTP) 언제 → 화면 처리
- 비고:
````

---

## 2. 작성 예시: 복용 체크

> 양식을 어떻게 채우는지 보여드리기 위한 예시입니다. 최종 내용은 민정님이 4번 섹션에서 확정합니다.

### [PATCH] /api/v1/intakes/{intake_id}
- 설명: 복용 기록을 체크하거나 취소합니다. 그날 복용을 모두 마치면 꽃이 핍니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-005, REQ-MED-016, REQ-MED-017
- 관련 화면: A-2 홈(원형 약통 칸, 체크리스트)
- 관련 테이블: `intake_logs`, `daily_flowers`
- Path / Query: Path `intake_id`(`intake_logs.id`)
- Request Body:

  ```json
  { "status": "taken" }
  ```
  `status`는 `taken`(체크) 또는 `pending`(체크 취소)입니다.
- Response Body (200):

  ```json
  {
    "intake_id": 3021,
    "status": "taken",
    "taken_at": "2026-11-20T18:42:10+09:00",
    "day_summary": { "log_date": "2026-11-20", "done_count": 3, "total_count": 3 },
    "flower": { "bloomed": true, "just_bloomed": true }
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 기록·다른 회원의 기록 → 목록 새로고침 / `INTAKE_EDIT_EXPIRED`(422) 최근 3일보다 이전 기록 → "3일이 지난 기록은 수정할 수 없어요"
- 비고:
  - `day_summary`에서 필요시 복용 약은 개수에서 제외합니다.
  - `flower.just_bloomed`가 `true`이면 프론트가 꽃 피는 애니메이션을 보여줍니다.
  - 체크 취소로 하루 완료가 풀리면 `bloomed: false`가 되고 꽃은 삭제됩니다.
  - `intake_logs` 갱신과 `daily_flowers` 생성·삭제는 한 트랜잭션으로 처리합니다.

---

## 3. 1차 API 목록

경로 앞의 `/api/v1`은 생략했습니다. AI 파트가 먼저 정리한 API는 AI 파트 기획 문서 6장의 이름을 그대로 가져왔습니다. 합계 28개 + 내부 함수 4개입니다(민정 7+내부 1 · 채민 8+내부 1 · 유정 6+내부 1 · 설아 7+내부 1). `GET /users/me`, `GET·PUT /users/me/health-profile`은 명세는 4장(민정), 구현은 설아입니다(11/23).

| 영역 | 메서드 | 경로 | 설명 | 요구사항 | 화면 | 담당 | 상태 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 인증 | POST | `/auth/kakao` | 카카오 인가 코드로 로그인·가입, 토큰 발급 | USER-002 | A-1 | 민정 | 리뷰 요청 |
| 인증 | POST | `/auth/refresh` | 토큰 재발급 | USER-006 | - | 민정 | 리뷰 요청 |
| 인증 | POST | `/auth/logout` | 로그아웃(리프레시 토큰 무효화) | USER-006 | 공통 헤더 | 민정 | 리뷰 요청 |
| 인증 | POST | `/auth/demo` | 데모 계정으로 둘러보기: 데모 회원 만들기·토큰 발급(2차) | USER-014 | A-1 | 설아 | 리뷰 요청 |
| 회원 | GET | `/users/me` | 내 정보 | USER-008 | E-1 | 설아(명세 4장) | 확정 |
| 회원 | POST | `/users/me/profile` | 추가 정보 입력 + 필수 약관 동의 | USER-002 | A-1 | 민정 | 리뷰 요청 |
| 회원 | GET | `/users/me/health-profile` | 건강 프로필 조회 | USER-010 | E-2 | 설아(명세 4장) | 확정 |
| 회원 | PUT | `/users/me/health-profile` | 건강 프로필 저장(기저질환 포함) | USER-010 | E-2 | 설아(명세 4장) | 확정 |
| 복약 | GET | `/intakes?date=` | 날짜별 복용 기록(최근 3일) | MED-005 | A-2 | 민정 | 리뷰 요청 |
| 복약 | PATCH | `/intakes/{intake_id}` | 복용 체크·취소 + 꽃 결과 | MED-005·017 | A-2 | 민정 | 리뷰 요청 |
| 처방 | POST | `/prescriptions` | 처방 직접 입력(약 검색 + 숫자 입력 + 복용 조건 선택) → `create_prescription()` | MED-001 | B-1(직접 입력) | 민정 | 리뷰 요청 |
| 홈 | GET | `/home?date=` | 날짜별 원형 약통 화면 데이터 한 번에(`GET /intakes` 값 + 요일 미니 약통·다음 복용·가이드 안내) | MED-005·008·009·016·017 | A-2 | 설아 | 리뷰 요청 |
| 내 약 | GET | `/prescription-items/{prescription_item_id}` | 약 상세: 내 복용 정보 + 공공데이터(매칭 안 된 약은 `null`) | MED-002, OCR-005 | C-2 | 설아 | 리뷰 요청 |
| 처방 | GET | `/prescriptions` | 처방 목록(복용 중 / 종료) | MED-002 | C-1 | 설아 | 리뷰 요청 |
| 처방 | GET | `/prescriptions/{prescription_id}` | 처방 상세(약·복용 조건·시간표) | MED-002 | C-1 | 설아 | 리뷰 요청 |
| 처방 등록 | POST | `/scans` | 처방전·약봉투 파일 업로드 → 읽기 시작(202) | OCR-001·002 | B-1 | 설아 | 리뷰 요청 |
| 처방 등록 | GET | `/scans/{scan_id}` | 진행 상태 또는 인식 결과 | OCR-002·003·004 | B-1, B-2 | 설아 | 리뷰 요청 |
| 처방 등록 | PATCH | `/scans/{scan_id}` | 인식 결과 수정·문서 종류 다시 고르기 | OCR-001·004 | B-2 | 설아 | 리뷰 요청 |
| 처방 등록 | GET | `/scans/{scan_id}/pages/{page_no}/image` | 원본 페이지 이미지 | OCR-004 | B-2 | 설아 | 리뷰 요청 |
| 처방 등록 | POST | `/scans/{scan_id}/confirm` | 확정 → `create_prescription()` 호출 → 원본 삭제 | OCR-004 | B-2 | 설아 | 리뷰 요청 |
| 처방 등록 | DELETE | `/scans/{scan_id}` | 읽는 중 취소 → 작업 중단·원본 바로 삭제 | OCR-002, NFR-004 | B-1, B-2 | 설아 | 리뷰 요청 |
| 약 정보 | GET | `/drugs?q=&limit=` | 약 검색(OCR 매칭 후보는 `limit=3`, 직접 입력 검색은 기본 10) | OCR-005, MED-001 | B-2, B-1(직접 입력) | 설아 | 리뷰 요청 |
| 처방 등록 | PATCH | `/dose-conditions/{condition_id}` | '복용 조건 확인 필요' 항목을 회원이 고름 | MED-008 | B-2 | 설아 | 리뷰 요청 |
| 가이드 | GET | `/prescriptions/{prescription_id}/guides` | 복약·생활습관 가이드 보기(만드는 중이면 진행 상태) | GUIDE-001·002·004·006·007 | D-2, C-1 | 유정 | 리뷰 요청 |
| 가이드 | POST | `/prescriptions/{prescription_id}/guides/retry` | 실패 화면의 [다시 시도] | GUIDE-007 | D-2 | 유정 | 리뷰 요청 |
| 가이드 | POST | `/prescriptions/{prescription_id}/guides/regenerate` | 다 만든 가이드 [다시 만들기](2차, 7-2-1) | GUIDE-005 | D-2 | 설아 | 리뷰 요청 |
| 가이드 | GET | `/guides` | 내 가이드 목록 | GUIDE-004 | D-1 | 유정 | 리뷰 요청 |
| 챗봇 | GET | `/chat/suggestions` | 추천 질문 3개 | CHAT-001 | F-1 | 유정 | 리뷰 요청 |
| 챗봇 | POST | `/chat/sessions` | 채팅창을 열 때 새 대화 만들기 | CHAT-001 | F-1 | 유정 | 리뷰 요청 |
| 챗봇 | GET | `/chat/sessions` | 이전 대화 목록(2차) | CHAT-003 | F-1 | 유정 | 리뷰 요청 |
| 챗봇 | GET | `/chat/sessions/{session_id}/messages` | 이전 대화 내용 보기(2차) | CHAT-003, VERI-007 | F-1 | 유정 | 리뷰 요청 |
| 챗봇 | DELETE | `/chat/sessions/{session_id}` | 대화 지우기(2차) | CHAT-003 | F-1 | 유정 | 리뷰 요청 |
| 챗봇 | POST | `/chat/sessions/{session_id}/messages` | 질문 보내기 → 답변(SSE) | CHAT-001·002·004·005, VERI-004 | F-1 | 유정 | 리뷰 요청 |
| 내부 | - | `verify_guide()` | 가이드 검증(원문 대조·빠진 약·금지 표현) | VERI-001·002·004 | - | 설아 | 리뷰 요청 |
| 내부 | - | `record_guide_attempt()` | 가이드 시도마다 검증 결과를 `guide_attempts`에 저장(2차, 6-5) | VERI-006 | - | 설아 | 리뷰 요청 |
| 내부 | - | `check_evidence()` | 복약 가이드 문장과 공공데이터 원문의 임베딩 유사도로 '출처 확인됨' 표시(3차, 6-6) | VERI-003 | - | 설아 | 리뷰 요청 |
| 알림 | POST | `/push-subscriptions` | 이 기기 웹 푸시 켜기(2차, 7-G) | NOTI-002 | E(알림 설정) | 설아 | 리뷰 요청 |
| 알림 | DELETE | `/push-subscriptions?endpoint=` | 이 기기 웹 푸시 끄기(2차, 7-G) | NOTI-002 | E(알림 설정) | 설아 | 리뷰 요청 |
| 내부 | - | `start_guide_generation()` | 처방 확정 후 가이드 생성 시작(비동기) | GUIDE-001·002 | - | 유정 | 리뷰 요청 |
| 내부 | - | `get_confirmed_prescription()` | 확정 처방 + 회차별 복용 조건 조회 | OCR-004, MED-008 | - | 설아 | 리뷰 요청 |
| 내부 | - | `create_prescription()` | 처방 저장 → 시간표 계산 → 복용 기록 생성 → 가이드 생성 시작(OCR 확정·직접 입력 공용) | OCR-004, MED-001·009 | - | 민정 | 리뷰 요청 |

---

### 3-1. API가 아닌 작업 분담

API 개수만으로는 보이지 않는 작업을 함께 나눕니다.

| 작업 | 담당 | 내용 |
| --- | --- | --- |
| 공통 규칙·인증 미들웨어 | 민정 | 1번 공통 규칙 확정, JWT 인증·`PROFILE_REQUIRED` 처리 |
| 공통 테이블 | 민정 | `users`, `prescriptions`, `prescription_items`, `dose_conditions`처럼 여러 사람이 쓰는 테이블의 모델·마이그레이션을 먼저 올립니다. 나머지 테이블은 각자 자기 API가 쓰는 테이블을 만듭니다 |
| 처방 저장 함수 | 민정 | `create_prescription()` 하나로 처방·약·복용 조건 저장, 기본 일과로 `dose_schedules` 계산, `intake_logs` 생성, `start_guide_generation()` 호출까지 한 번에 처리합니다. OCR 확정과 직접 입력이 모두 이 함수를 부르므로 저장 로직이 두 벌로 갈라지지 않습니다 |
| 공공데이터 `drugs` 적재 | 유정 | RAG용 e약은요 데이터를 받을 때 `drugs` 테이블에도 함께 넣습니다. 같은 데이터를 두 번 받지 않도록 한 파이프라인으로 처리합니다 |
| 개인정보 가리기 함수 | 설아 | `mask_text()`: OCR 결과·챗봇 질문을 저장하거나 LLM에 보내기 전에 이름·주민등록번호·환자번호·면허번호·연락처를 가립니다(NFR-004). OCR(6장)과 챗봇(7-6)이 같은 함수를 씁니다 |
| 백엔드 배포 | 재경 | EC2 + Docker Compose (NFR-007). 주소는 `https://daol.site` 하나입니다(11/23 도메인 구매): EC2에 Elastic IP를 붙이고, Nginx에 Let's Encrypt 인증서를 붙입니다(DNS A 레코드는 설아). Nginx가 프론트 빌드 파일을 내보내고 `/api/`만 FastAPI로 넘겨서 화면과 API가 같은 주소이므로 CORS credentials 설정은 하지 않습니다(4-1, ARCHITECTURE D2) |
| 프론트 배포 | 설아 | EC2의 Nginx가 빌드 파일(`npm run build` → `dist`)을 내보냅니다(모든 주소 → `index.html`). API는 같은 주소의 상대 경로 `/api/v1/...`로 부릅니다(4-1). 로컬 개발은 개발 서버 프록시(`/api` → `localhost:8000`)로 같은 구조를 씁니다. 30MB 업로드·챗봇 SSE는 Nginx 설정(`client_max_body_size 30M`, SSE 버퍼링 끄기·대기 시간)으로 챙깁니다(ARCHITECTURE D2·6장, 11/27 회의 안건 1) |

---

<!-- 민정 START · 인증·회원 -->
## 4. 인증·회원 / 복용 기록 / 처방 직접 입력

담당: 민정 · 관련 화면: A-1, A-2, B-1(직접 입력), E-1, E-2 · 관련 테이블: `users`, `user_consents`, `refresh_tokens`, `health_profiles`, `user_conditions`, `daily_routines`(2차), `intake_logs`, `daily_flowers`, `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules` · 내부 함수: `create_prescription()`

> 1-4 양식으로 작성했습니다. 필드 이름과 enum 값은 PR된 1차 ERD(`daol_erd_phase1.dbml`, 테이블 20개)에 맞췄습니다. 처방 입력은 6장 확정 API와 같은 모양을 쓰고 `create_prescription()`에서 ERD 이름으로 바꿔 저장합니다. 6·7장에서 민정에게 온 질문의 답과 ERD 수정 제안은 4-8·4-9에 모았습니다.

### 4-0. 이 섹션에서 추가하는 에러 코드

| code | HTTP | 언제 | 화면 처리 |
| --- | --- | --- | --- |
| `KAKAO_AUTH_FAILED` | 401 | 인가 코드가 잘못됐거나 만료됨, 카카오 사용자 정보를 받지 못함 | "카카오 로그인에 실패했어요. 다시 시도해 주세요" → 로그인 페이지 |
| `REJOIN_RESTRICTED` | 403 | 탈퇴한 지 30일이 지나지 않은 카카오 계정 | `message`를 그대로 표시 |
| `REFRESH_TOKEN_EXPIRED` | 401 | 리프레시 토큰이 없음·만료·무효화됨 | "로그인이 만료되었습니다" → 로그인 페이지. 재발급을 다시 시도하지 않습니다 |
| `PROFILE_ALREADY_COMPLETED` | 409 | 추가 정보를 이미 입력한 회원이 다시 호출 | `GET /users/me`를 다시 불러 홈으로 이동 |
| `INTAKE_EDIT_EXPIRED` | 422 | 수정 가능 기간(오늘−3일 ~ 오늘)보다 이전 기록 | "3일이 지난 기록은 수정할 수 없어요" |
| `INTAKE_FUTURE_DATE` | 422 | 내일 이후 날짜의 기록을 체크 | "아직 오지 않은 날은 체크할 수 없어요" |
| `DRUG_NOT_FOUND` | 422 | 직접 입력(4장)·OCR 확정(6장)에서 `drugs`에 없는 `drug_id`를 보냄 | "약을 다시 검색해서 골라 주세요" |
| `PRESCRIPTION_ALREADY_ENDED` | 422 | 시작일과 총 일수로 계산한 종료일이 오늘보다 이전 | "이미 복용이 끝난 처방이에요. 시작일을 확인해 주세요" |
| `DEMO_NOT_ALLOWED` | 403 | (2차, USER-014) 데모 회원이 데모에서 막은 기능(사진 업로드 `POST /scans`, 가이드 다시 만들기 7-2-1, 프로필 사진 올리기 7-F `PATCH /users/me`의 `profile_image`)을 부름 | "카카오로 시작하면 쓸 수 있어요" + [카카오로 시작하기] |
| `DEMO_CLOSED` | 429 | (2차, USER-014) 데모 회원 전체의 오늘 AI 사용량이 상한을 넘었는데 데모 회원이 AI를 쓰는 기능(직접 입력·가이드 다시 시도·챗봇 질문)을 부름 | "오늘 데모 체험이 마감됐어요. 카카오로 시작해 보세요" + [카카오로 시작하기] |
| `DEMO_UNAVAILABLE` | 503 | (2차, USER-014) 둘러보기를 지금 만들 수 없음(데모 원본 회원이 없거나 가이드가 다 만들어지지 않음, Redis 연결 실패) | "지금은 둘러보기를 쓸 수 없어요" |

`REJOIN_RESTRICTED`는 1-1 형식에 날짜 하나를 더해서 내려줍니다.

```json
{ "code": "REJOIN_RESTRICTED", "message": "탈퇴 후 30일 동안은 다시 가입할 수 없어요. 12월 15일부터 가입할 수 있어요", "rejoin_available_date": "2026-12-15" }
```

`VALIDATION_ERROR`의 `fields`는 1-1에 적은 `{ "필드 경로": "사유 문장" }` 형식을 따릅니다.

```json
{ "code": "VALIDATION_ERROR", "message": "입력한 내용을 확인해 주세요", "fields": { "items[0].total_days": "1~365일 사이로 입력해 주세요" } }
```

### 4-1. 리프레시 토큰 전달 방식

요구사항(REQ-USER-006 비고, REQ-NFR-003)대로 리프레시 토큰은 HttpOnly 쿠키로 주고받습니다. 액세스 토큰만 응답 본문에 담습니다.

| 항목 | 값 |
| --- | --- |
| 쿠키 | `refresh_token=...; HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth; Max-Age=1209600`(14일). `Domain`은 넣지 않습니다(호스트 전용 쿠키). 브라우저는 HTTPS인 `https://daol.site`(EC2 Nginx)와 통신합니다(REQ-NFR-003, 11/23 도메인 구매) |
| 액세스 토큰 | 응답 본문 `access_token`. 프론트는 메모리에만 보관하고 localStorage에 저장하지 않습니다 |
| 서버 저장 | `refresh_tokens.token_hash`(SHA-256), `expires_at`(14일), `revoked_at`(무효화 시각) |
| 배포 구조 | EC2의 Nginx가 프론트와 `/api/`를 같은 주소(`daol.site`)로 내보냅니다(ARCHITECTURE D2, 11/27 회의 안건 1). 화면과 API가 같은 주소라 쿠키가 퍼스트파티가 되므로 `SameSite=Lax`로 충분하고, CORS `allow_credentials`·`credentials: "include"` 설정이 필요 없습니다. 프론트는 API를 상대 경로(`/api/v1/...`)로 부릅니다. `SameSite=None` 교차 사이트 쿠키는 사파리가 기본으로 막고 크롬도 막는 쪽이라 쓰지 않습니다(설아님 제안, 11/23) |
| 대안(Plan B) | 없음. Vercel 프록시가 30MB 업로드·챗봇 SSE를 통과하지 못할 걱정을 없애려고 11/27에 Nginx로 바꿨습니다. 'Vercel + rewrites'와 'Vercel·EC2 두 주소 직접 호출(CORS credentials 필요)'은 고르지 않은 안입니다(ARCHITECTURE D2) |

### [POST] /api/v1/auth/kakao
- 설명: 카카오 인가 코드로 로그인합니다. 처음 온 카카오 계정이면 회원을 만든 뒤 로그인합니다.
- 인증: 불필요
- 관련 요구사항: REQ-USER-002, REQ-NFR-003
- 관련 화면: A-1 로그인
- 관련 테이블: `users`, `refresh_tokens`
- Path / Query: 없음
- Request Body:

  ```json
  { "code": "카카오가 redirect_uri로 넘겨준 인가 코드" }
  ```
  `redirect_uri`는 받지 않고 서버 환경 변수(`KAKAO_REDIRECT_URI`)를 씁니다. 카카오 개발자 콘솔에 등록한 값과 같아야 합니다.
- Response Body (200):

  ```json
  {
    "access_token": "eyJhbGciOiJIUzI1NiIs...",
    "token_type": "Bearer",
    "expires_in": 1800,
    "is_new_user": true,
    "is_profile_completed": false,
    "user": { "user_id": 17, "nickname": "다올이a3f9" }
  }
  ```
  응답 헤더 `Set-Cookie`로 리프레시 토큰을 함께 내려줍니다(4-1).
- 에러: `VALIDATION_ERROR`(422) `code` 없음 / `KAKAO_AUTH_FAILED`(401) 인가 코드 오류 → 로그인 페이지 + 안내 / `REJOIN_RESTRICTED`(403) 탈퇴 30일 이내 → 안내 문구 표시 / `EXTERNAL_API_ERROR`(502) 카카오 서버 응답 없음 → "카카오 로그인에 실패했어요. 다시 시도해 주세요"
- 비고:
  - 처리 순서: 인가 코드 → 카카오 토큰 발급 → 사용자 정보 조회 → `users.kakao_id`로 조회 → 없으면 생성 → JWT 발급
  - 회원 식별은 `kakao_id`(카카오 회원번호)만 씁니다. 이메일은 회원이 동의한 경우에만 `users.email`에 저장하고, 없으면 `null`입니다.
  - 닉네임(`users.nickname`, 2~10자, unique)이 이미 있으면 뒤에 무작위 4자리(영문 소문자·숫자)를 붙입니다. 붙인 결과가 10자를 넘으면 카카오 닉네임 앞부분을 6자로 자르고 붙입니다. 카카오 닉네임이 1자면 무작위 4자리를 붙여 2자 이상으로 만듭니다.
  - 카카오 동의 화면에서 취소하면 카카오가 `error=access_denied`로 돌려보냅니다. 이때 프론트는 이 API를 부르지 않고 "카카오 로그인이 취소되었어요"를 보여줍니다.
  - 탈퇴 판정: `users.status = withdrawn`이고 `withdrawn_at` + 30일이 지나지 않았으면 `REJOIN_RESTRICTED`입니다. 30일 뒤에는 행이 영구 삭제되므로 같은 카카오 계정이 새 회원으로 가입됩니다. 탈퇴 기능(REQ-USER-011)은 2차지만 이 판정은 1차에 둡니다.
  - 1차 ERD에는 프로필 이미지 칸, `talk_message` 동의 값, 카카오 토큰 칸이 없어서 셋 다 저장하지 않습니다(4-8). 1차 카카오 동의 항목에서는 `talk_message`를 뺍니다(11/23 결정, 4-8 E4). 카카오톡 알림(REQ-NOTI-005, 2차)을 붙일 때 알림 설정에서 추가 동의를 받습니다.
  - 파트너 간단 가입(2차)은 `signup_type`이 생길 때 이 API에 추가합니다.

### [POST] /api/v1/auth/refresh
- 설명: 쿠키의 리프레시 토큰으로 새 액세스 토큰을 발급합니다. 리프레시 토큰도 새것으로 바꿉니다(회전).
- 인증: 불필요(쿠키 `refresh_token` 필요)
- 관련 요구사항: REQ-USER-006, REQ-NFR-003
- 관련 화면: - (API가 `UNAUTHORIZED`를 돌려주면 프론트가 자동 호출)
- 관련 테이블: `refresh_tokens`, `users`
- Path / Query: 없음
- Request Body: 없음
- Response Body (200):

  ```json
  { "access_token": "eyJhbGciOiJIUzI1NiIs...", "token_type": "Bearer", "expires_in": 1800 }
  ```
  새 리프레시 토큰은 `Set-Cookie`로 내려주고, `expires_at`은 새로 발급한 시점부터 14일입니다.
- 에러: `REFRESH_TOKEN_EXPIRED`(401) 쿠키 없음·만료·무효화·탈퇴 회원 → "로그인이 만료되었습니다" 후 로그인 페이지
- 비고:
  - 쓴 리프레시 토큰은 바로 `revoked_at`을 채웁니다. 이미 무효화된 토큰이 다시 들어오면 탈취로 보고 그 회원의 리프레시 토큰을 모두 무효화합니다.
  - 프론트 흐름: `UNAUTHORIZED`(401) → 재발급 1회 → 성공하면 원래 요청을 다시 보냅니다. 여러 요청이 동시에 401을 받으면 재발급은 한 번만 부르고 나머지는 그 결과를 기다리게 해 주세요. 회전 방식이라 두 번 부르면 두 번째가 실패합니다. 프론트가 재발급 요청을 하나로 묶어(single-flight) 처리합니다(설아님 확인, 11/23)
  - 재발급이 `REFRESH_TOKEN_EXPIRED`이면 다시 재발급하지 않습니다(무한 반복 방지).
  - 재발급할 때마다 만료일도 새로 14일로 잡습니다. 매일 여는 복약 앱이라, 14일 안에 한 번이라도 열면 로그인이 계속 유지됩니다(11/26 설아님 리뷰).
  - `users.status = withdrawn`인 회원은 `REFRESH_TOKEN_EXPIRED`입니다.

### [POST] /api/v1/auth/logout
- 설명: 이 기기의 리프레시 토큰을 무효화하고 쿠키를 지웁니다.
- 인증: 필요
- 관련 요구사항: REQ-USER-006
- 관련 화면: 공통 헤더(로그아웃 버튼)
- 관련 테이블: `refresh_tokens`
- Path / Query: 없음
- Request Body: 없음
- Response Body (204): 본문 없음. `Set-Cookie: refresh_token=; Max-Age=0; Path=/api/v1/auth; HttpOnly; Secure; SameSite=Lax`로 쿠키를 지웁니다.
- 에러: `UNAUTHORIZED`(401) → 재발급 후 다시 시도, 재발급도 실패하면 이미 로그아웃된 것으로 보고 메인 페이지로
- 비고:
  - 쿠키가 없거나 이미 무효화된 토큰이어도 204를 돌려줍니다. 여러 번 눌러도 결과가 같습니다.
  - 이 기기의 토큰 행만 `revoked_at`을 채우고, 다른 기기의 로그인은 유지됩니다.
  - 액세스 토큰은 블랙리스트를 두지 않아 만료(30분)까지 유효합니다. 프론트는 메모리의 액세스 토큰을 지우고 메인 페이지로 이동합니다.

### [POST] /api/v1/auth/demo (2차)
- 설명: 로그인 화면의 [로그인 없이 둘러보기]입니다. 부를 때마다 새 데모 회원을 만들고, 샘플 처방·완성된 가이드·지난 6일 복용 기록을 넣은 뒤 로그인합니다.
- 인증: 불필요
- 관련 요구사항: REQ-USER-014
- 관련 화면: A-1-1 로그인(둘러보기 버튼은 이 화면에만 둠)
- 관련 테이블: `users`, `user_consents`, `health_profiles`, `refresh_tokens`, `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `intake_logs`, `daily_flowers`, `guides`
- Path / Query: 없음
- Request Body: 없음
- Response Body (200): `POST /auth/kakao`와 같은 모양입니다. 리프레시 토큰도 같은 쿠키로 내려줍니다(4-1).

  ```json
  {
    "access_token": "eyJhbGciOiJIUzI1NiIs...",
    "token_type": "Bearer",
    "expires_in": 1800,
    "is_new_user": true,
    "is_profile_completed": true,
    "user": { "user_id": 203, "nickname": "체험회원k2m7" }
  }
  ```
- 에러: `NOT_FOUND`(404) 둘러보기가 꺼져 있음(서버 `DEMO_ENABLED=false`) / `RATE_LIMITED`(429) 같은 IP에서 오늘 만든 데모 회원이 한도를 넘음 → "오늘은 더 둘러볼 수 없어요. 카카오로 시작해 보세요" / `DEMO_UNAVAILABLE`(503) → "지금은 둘러보기를 쓸 수 없어요"
- 비고:
  - 데모 회원: `kakao_id = demo:<uuid>`, `signup_type = demo`, `is_profile_completed = true`. 이름·생년월일·성별은 체험용 값, 필수 동의 3개는 `agreed = true`로 넣어 추가 정보 입력(A-1-2)을 건너뜁니다. 닉네임은 `체험회원` + 무작위 4자리이고, 겹치면 `/auth/kakao`와 같은 규칙으로 다시 붙입니다. 건강 프로필은 원본 회원과 같게 넣고 기저질환은 넣지 않습니다.
  - 데모 원본 회원: `kakao_id = demo_template`, `signup_type = demo`인 회원 1명입니다. 배포 때 `uv run python -m app.jobs.demo_template`으로 한 번 만들고, 공용 테스트 처방 2건(Case 07·05)을 실제 파이프라인으로 등록해 가이드를 만들어 둡니다(가이드가 다 만들어질 때까지 기다림, 다시 만들기는 `--reset`). 원본 회원으로는 로그인하지 않고, 24시간 삭제·IP 한도·직접 입력 한도·데모 AI 상한에서 뺍니다. `--reset`은 지우기와 다시 만들기를 한 트랜잭션으로 해서, 만들다 실패하면 기존 원본 회원이 그대로 남습니다.
  - 복사 규칙: 원본 회원의 처방·약·복용 조건·시간표와 가이드를 복사합니다. 처방 시작일은 오늘−6일로 옮기고, `document`와 `continued_from_item`은 `null`입니다. 가이드는 `content`·`status`·검증 결과(`check`)를 그대로 두고 복약 가이드의 `prescription_item_id`만 새 값으로 바꿉니다. 그래서 둘러보기 1번에 LLM을 부르지 않습니다. 지난 6일 복용 기록과 꽃은 새로 만듭니다. 응답·조회 어디에도 원본 회원의 id는 나오지 않습니다.
  - 회원·처방·기록·가이드는 한 트랜잭션으로 만듭니다. 중간에 실패하면 회원 행도 남지 않습니다. 원본 회원이 없거나 원본 가이드가 다 만든 상태(`completed`·`completed_with_replacements`, 7-2-1과 같음)가 아니면 `DEMO_UNAVAILABLE`입니다.
  - IP 한도: 같은 IP에서 하루(KST 0시 기준) 5개(제안값)까지 만듭니다. IP는 Nginx가 덮어쓰는 `X-Real-IP`만 보고(`X-Forwarded-For` 앞부분은 방문자가 바꿀 수 있음), Redis 카운터로 셉니다. 원본 회원이 준비됐는지 먼저 보고 세므로, 준비되지 않아 `DEMO_UNAVAILABLE`이면 횟수가 줄지 않습니다. IP는 DB에 저장하지 않습니다. Redis에 연결하지 못하면 `DEMO_UNAVAILABLE`입니다.
  - 데모 회원은 만든 지 24시간이 지나면 정리 작업(cleanup)이 지웁니다. 연결된 행은 CASCADE로 같이 지워집니다. 지워진 뒤 재발급을 부르면 `REFRESH_TOKEN_EXPIRED`(401)이고, 프론트는 로그인 화면에 "둘러보기 시간이 끝났어요"를 보여 줍니다.
  - 데모 회원 기능 제한:

    | 기능 | API | 데모 회원 |
    | --- | --- | --- |
    | 사진 업로드 | `POST /scans` | 막음 → `DEMO_NOT_ALLOWED`(403) |
    | 가이드 다시 만들기 | 7-2-1 | 막음 → `DEMO_NOT_ALLOWED`(403) |
    | 처방 직접 입력 | `POST /prescriptions` | 하루 3회, 4번째부터 `RATE_LIMITED`(429). 샘플 처방은 `source = ocr`라 세지 않음 |
    | 챗봇 질문 | 7-6 | 하루 10회(일반 회원 50회, CHAT-006과 같은 차감 규칙) |
    | 가이드 다시 시도 | 7-2 | 일반 회원과 같음 |
    | 처방 삭제 | `DELETE /prescriptions/{prescription_id}`(2차, MED-004) | 막음 → `DEMO_NOT_ALLOWED`(403) "카카오로 시작하면 쓸 수 있어요" |
    | 처방 수정 | MED-004 수정 API | 일반 회원과 같음 |
    | 프로필 사진 올리기 | 7-F `PATCH /users/me`의 `profile_image` | 막음 → `DEMO_NOT_ALLOWED`(403). 닉네임 수정·사진 지우기(`remove_profile_image`)는 일반 회원과 같음 |

    프로필 사진을 막는 이유: 방문자가 올린 사진 파일이 서버에 쌓이지 않게 합니다. 체험에 꼭 필요한 기능이 아니고, 24시간 정리에서 지울 파일도 생기지 않습니다(12/17 팀장 결정).

    처방 삭제를 막는 이유: 삭제는 처방 행을 실제로 지우는데 직접 입력 하루 3회를 오늘 만든 처방 수로 세서, 만들고 지우기를 반복하면 3회를 넘길 수 있습니다(12/15 디스코드 생활 일과 API 스레드).

  - 데모 전체 하루 AI 사용량 상한: LLM을 부를 때마다 `llm_call_logs.is_demo`에 데모 회원 여부를 적습니다. 직접 입력·가이드 다시 시도·챗봇 질문은 시작 전에 오늘(KST) `is_demo = true` 행 수를 보고, 300개(제안값) 이상이면 `DEMO_CLOSED`(429)입니다. 임베딩(`purpose = embed`)도 `is_demo`를 적지만 상한에서는 세지 않습니다(질문 하나가 여러 번으로 세어지지 않게). 세기와 호출 사이에 잠금이 없어 진행 중인 호출만큼 조금 넘을 수 있습니다(7-C 알약 확인 하루 20회와 같은 수준).

### [GET] /api/v1/users/me
- 설명: 로그인한 회원의 정보입니다. 앱을 처음 열 때 추가 정보 입력 화면으로 보낼지 판단하는 데도 씁니다.
- 인증: 필요(`PROFILE_REQUIRED` 예외 API)
- 관련 요구사항: REQ-USER-008, REQ-USER-002
- 관련 화면: E-1 내 정보, 앱 시작 시 라우팅(프론트가 앱 시작 때 이 API로 추가 정보 입력 화면 / 홈을 고릅니다)
- 관련 테이블: `users`
- Path / Query: 없음
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "user_id": 17,
    "nickname": "다올이a3f9",
    "email": "daol@example.com",
    "name": "김다올",
    "birth_date": "1958-03-14",
    "gender": "female",
    "profile_image_url": null,
    "is_profile_completed": true,
    "is_demo": false,
    "is_partner": false,
    "created_at": "2026-11-20T10:12:00+09:00"
  }
  ```
  추가 정보 입력 전이면 `name`, `birth_date`, `gender`가 `null`이고 `is_profile_completed`가 `false`입니다.
- 에러: `UNAUTHORIZED`(401) → 재발급
- 비고:
  - `is_profile_completed`는 `users.is_profile_completed` 값입니다. 추가 정보 입력과 필수 약관 3종 동의를 마칠 때 `true`가 됩니다.
  - `users.gender`는 enum이 없는 `varchar(10)`이라 값을 이 문서에서 `male / female`로 정합니다. ERD에 enum 추가를 제안합니다(4-8).
  - 내 정보 화면(REQ-USER-008)은 2차지만, 라우팅에 필요해서 API는 1차에 만듭니다.
  - [2차] `profile_image_url`: 사진이 없으면 `null`, 있으면 `/api/v1/users/me/profile-image?v=...` (7-F). 프론트는 `apiBlob()`으로 받아서 보여 줌
  - `is_demo`(2차, USER-014)는 `users.signup_type = demo`이면 `true`입니다. 프론트는 `true`면 화면 위쪽에 둘러보는 중 안내를 띄우고, 사진 업로드·가이드 다시 만들기 버튼 대신 '카카오로 시작하면 쓸 수 있어요'를 보여 줍니다.
  - `is_partner`(2차, NOTI-006)는 `users.signup_type = partner`(파트너 초대 링크로 간단 가입)이면 `true`입니다. 프론트는 `true`이고 추가 정보 입력 전이면 A-1-2 대신 파트너 화면(`/partner`)으로 보냅니다. 추가 정보를 입력해 회원이 되면 일반 화면을 씁니다.

### [POST] /api/v1/users/me/profile
- 설명: 최초 로그인 직후 추가 정보(이름·생년월일·성별)와 필수 약관 동의를 받습니다. 성공하면 서비스 화면으로 들어갈 수 있습니다.
- 인증: 필요(`PROFILE_REQUIRED` 예외 API)
- 관련 요구사항: REQ-USER-002, REQ-NFR-004
- 관련 화면: A-1 추가 정보 입력
- 관련 테이블: `users`, `user_consents`
- Path / Query: 없음
- Request Body:

  ```json
  {
    "name": "김다올",
    "birth_date": "1958-03-14",
    "gender": "female",
    "consents": [
      { "consent_type": "terms", "agreed": true },
      { "consent_type": "privacy", "agreed": true },
      { "consent_type": "sensitive_health", "agreed": true }
    ]
  }
  ```

  | 필드 | 규칙 |
  | --- | --- |
  | `name` | 필수, 앞뒤 공백 제거 후 1~20자 |
  | `birth_date` | 필수, `YYYY-MM-DD`. 사유: 1900-01-01 이전이면 "1900년 1월 1일 이후 날짜를 입력해 주세요", 오늘보다 뒤면 "미래 날짜는 입력할 수 없어요", 만 14세 미만이면 "만 14세 이상만 가입할 수 있어요"(14번째 생일 당일부터 가입 가능) |
  | `gender` | 필수, `male / female` |
  | `consents` | `consent_type` 3종(`terms` 이용약관 / `privacy` 개인정보 수집·이용 / `sensitive_health` 민감정보(건강정보) 수집·이용)이 모두 `agreed: true`여야 합니다. 사유: 3종 중 빠졌거나 `false`가 있으면 "필수 약관에 모두 동의해 주세요", 같은 종류가 두 번 있으면 "같은 약관이 두 번 들어 있어요" |
- Response Body (200): `GET /users/me`와 같은 형식이며 `is_profile_completed`가 `true`입니다.
- 에러: `VALIDATION_ERROR`(422) 입력값 오류·필수 동의 누락 → `fields` 항목 아래에 사유 표시 / `PROFILE_ALREADY_COMPLETED`(409) "이미 추가 정보를 입력했어요" → 홈으로 이동
- 비고:
  - `users`의 이름·생년월일·성별 저장, `user_consents` 3행 저장, `users.is_profile_completed = true`를 한 트랜잭션으로 처리합니다. `user_consents`는 (회원, 동의 종류)가 unique라 동의 종류마다 한 행입니다.
  - 이름·생년월일·성별은 이후 수정할 수 없으므로(REQ-USER-009) 두 번째 호출은 409로 막습니다.
  - 동의 일시는 `user_consents.agreed_at`(서버 시각)입니다. 약관 버전을 저장할 칸은 ERD에 없습니다(4-8).
  - 만 14세 미만은 법정대리인 동의가 필요해서 1차는 가입을 막습니다(4-9 13). 나이는 KST 오늘 날짜와 `birth_date`로 계산합니다.

### [GET] /api/v1/users/me/health-profile
- 설명: 건강 프로필을 조회합니다. 아직 입력하지 않았으면 404가 아니라 `is_registered: false`와 빈 값을 돌려줍니다. 404는 '없거나 다른 회원의 데이터'라는 뜻으로만 씁니다.
- 인증: 필요
- 관련 요구사항: REQ-USER-010
- 관련 화면: E-2 건강 프로필, '건강 프로필 입력' 팝업 판단(처방 저장 API를 부르기 전에 띄움, 11/23 설아님 동의)
- 관련 테이블: `health_profiles`, `user_conditions`
- Path / Query: 없음
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "is_registered": true,
    "height_cm": 162.5,
    "weight_kg": 58.0,
    "conditions": [
      { "condition_code": "hypertension", "condition_text": null },
      { "condition_code": "other", "condition_text": "갑상선 질환" }
    ],
    "allergies": "페니실린, 땅콩",
    "is_pregnant_or_nursing": null,
    "is_smoker": false,
    "drinks_per_week": 1,
    "exercise_per_week": 3,
    "updated_at": "2026-11-20T11:03:00+09:00"
  }
  ```
  입력 전(`health_profiles` 행 없음)이면 `is_registered: false`, `conditions: []`, 나머지 값은 모두 `null`입니다.
- 에러: `UNAUTHORIZED`(401) → 재발급
- 비고:
  - `is_registered`는 `health_profiles` 행이 있는지입니다(ERD: 행이 없으면 가이드 생성 전 입력 유도 팝업).
  - `condition_code` 값(ERD `user_conditions`): `hypertension`(고혈압) / `diabetes`(당뇨) / `dyslipidemia`(이상지질혈증) / `heart`(심장질환) / `kidney`(신장질환) / `liver`(간질환) / `other`(기타, `condition_text`에 직접 입력). 한글 이름은 프론트가 가집니다.
  - '없음'은 ERD대로 `user_conditions` 행이 없는 것으로 표현합니다. `is_registered: true`인데 `conditions: []`이면 '없음'을 고른 것입니다.
  - 가이드·챗봇 개인화 입력이라 이 값을 프롬프트에서 그대로 쓰는지 유정님과 확인합니다.

### [PUT] /api/v1/users/me/health-profile
- 설명: 건강 프로필을 저장합니다. 처음 등록과 수정에 같이 쓰며, 보낸 내용으로 전체를 바꿉니다.
- 인증: 필요
- 관련 요구사항: REQ-USER-010, REQ-NFR-004
- 관련 화면: E-2 건강 프로필
- 관련 테이블: `health_profiles`, `user_conditions`
- Path / Query: 없음
- Request Body:

  ```json
  {
    "height_cm": 162.5,
    "weight_kg": 58.0,
    "conditions": [
      { "condition_code": "hypertension" },
      { "condition_code": "other", "condition_text": "갑상선 질환" }
    ],
    "allergies": "페니실린, 땅콩",
    "is_pregnant_or_nursing": null,
    "is_smoker": false,
    "drinks_per_week": 1,
    "exercise_per_week": 3
  }
  ```

  | 필드 | 규칙 |
  | --- | --- |
  | `height_cm` | 50.0~250.0, 소수 첫째 자리까지, `null` 가능 |
  | `weight_kg` | 10.0~300.0, 소수 첫째 자리까지, `null` 가능 |
  | `conditions` | 0개 이상. '없음'은 빈 배열. `other`는 `condition_text` 1~200자 필수, 최대 5개. `other`를 뺀 같은 코드는 중복 불가 |
  | `allergies` | 0~200자, `null` 가능 |
  | `is_pregnant_or_nursing` | 회원 `gender`가 `female`일 때만 `true / false`. 그 외에는 `null`만 허용 |
  | `is_smoker` | `true / false / null` |
  | `drinks_per_week`, `exercise_per_week` | 0~7 정수, `null` 가능 |

  모든 항목을 비워 둘 수 있습니다(입력 최소화, REQ-NFR-016).
- Response Body (200): `GET /users/me/health-profile`과 같은 형식이며 `is_registered`가 `true`입니다.
- 에러: `VALIDATION_ERROR`(422) → `fields` 항목 아래에 사유 표시
- 비고:
  - ERD에서 암호화 칸은 `health_profiles.allergies`와 `user_conditions.condition_text`입니다(AES-256, REQ-NFR-004). 키·몸무게 등 숫자 칸은 평문입니다.
  - `health_profiles` upsert와 `user_conditions` 삭제 후 다시 넣기를 한 트랜잭션으로 처리합니다.
  - 이미 만든 가이드는 자동으로 다시 만들지 않습니다. 회원이 [가이드 다시 만들기](7-2-1)를 누르면 반영됩니다(12/14 #275 리뷰)

### [GET] /api/v1/intakes?date=
- 설명: 하루치 복용 기록을 복용 시각 순으로 돌려줍니다. 홈 아래 체크리스트 목록과 지난 날짜 확인·수정에 씁니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-005, REQ-MED-016
- 관련 화면: A-2 홈(체크리스트, 요일 미니 약통에서 지난 날짜를 눌렀을 때)
- 관련 테이블: `intake_logs`, `prescription_items`, `dose_conditions`, `dose_schedules`, `drugs`, `daily_flowers`
- Path / Query: Query `date`(`YYYY-MM-DD`, 생략하면 오늘(KST)). 조회는 오늘−6일 ~ 오늘(이번 주 일~토 요일 미니 약통의 지난 날짜가 모두 들어가는 범위), 수정은 오늘−3일 ~ 오늘
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "log_date": "2026-11-20",
    "is_editable": true,
    "uses_default_routine": true,
    "slots": [
      {
        "scheduled_time": "08:30",
        "items": [
          { "intake_id": 3019, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "아침 식후 30분", "status": "taken", "taken_at": "2026-11-20T08:41:05+09:00" }
        ]
      },
      {
        "scheduled_time": "13:00",
        "items": [
          { "intake_id": 3020, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "점심 식후 30분", "status": "taken", "taken_at": "2026-11-20T13:12:40+09:00" }
        ]
      },
      {
        "scheduled_time": "19:00",
        "items": [
          { "intake_id": 3021, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "저녁 식후 30분", "status": "pending", "taken_at": null }
        ]
      },
      {
        "scheduled_time": "23:00",
        "items": [
          { "intake_id": 3022, "prescription_id": 512, "prescription_item_id": 1302, "drug_name": "새싹캡슐", "dose_text": "1캡슐", "condition_label": "취침 전", "status": "pending", "taken_at": null }
        ]
      }
    ],
    "as_needed_items": [
      { "prescription_item_id": 1303, "drug_name": "햇살정", "dose_text": "1정", "condition_summary": "필요시 (하루 최대 3회)" }
    ],
    "schedule_check_items": [
      {
        "prescription_id": 512,
        "prescription_item_id": 1304,
        "drug_name": "물방울정",
        "dose_text": "1정",
        "condition_summary": "1일 2회 식후 30분 · 끼니 확인 필요",
        "schedule_status": "needs_check",
        "reason": "meal_unknown",
        "conditions": [
          { "condition_id": 5014, "dose_no": 1, "reason": "meal_unknown", "timing": "after_meal", "offset_min": 30 },
          { "condition_id": 5015, "dose_no": 2, "reason": "meal_unknown", "timing": "after_meal", "offset_min": 30 }
        ]
      },
      {
        "prescription_id": 512,
        "prescription_item_id": 1305,
        "drug_name": "구름정",
        "dose_text": "1정",
        "condition_summary": "복용 조건 확인 필요",
        "schedule_status": "needs_check",
        "reason": "timing_unknown"
      }
    ],
    "day_summary": { "log_date": "2026-11-20", "done_count": 2, "total_count": 4 },
    "flower": { "bloomed": false }
  }
  ```
- 에러: `VALIDATION_ERROR`(422) 날짜 형식 오류 또는 조회 범위 밖 → 날짜 이동 버튼 비활성화로 미리 막습니다
- 비고:
  - `slots`는 `intake_logs.scheduled_time`(그날 복용 시각 스냅샷)이 같은 기록끼리 묶습니다. 같은 끼니·식전/식후 30분 이내 묶음(REQ-MED-009, 12/3 회의 결정)은 홈 표시에서만 1차로 하므로 5장 `GET /home`이 이 칸을 다시 묶고, 이 API는 같은 시각끼리만 묶습니다. 병용 주의 확인 뒤 묶기는 2차입니다.
  - `drug_name`은 표시용 값입니다. `drug_id`가 있으면 `drugs.item_name`, 없으면 `prescription_items.drug_name_raw`입니다. `dose_text`는 `intake_logs.dose_text`(그날 용량 스냅샷)입니다.
  - `log_date`는 ERD상 '기상 ~ 다음 기상 전' 하루지만, 1차는 기본 일과(기상 07:00, 취침 23:00)라 KST 달력 날짜와 같습니다. 2차 생활 일과부터는 기본 일과에서도 00:00~03:00(취침과 기상 사이 가운데)이 '어제'입니다(4-10).
  - 지난 날짜의 `pending`은 `missed`로 바꿉니다. 스케줄러 없이 이 API와 PATCH가 불릴 때 오늘 이전 `pending`을 `missed`로 갱신합니다. 2차에 알림 스케줄러가 생기면 자정 작업으로 옮깁니다. `GET /home?date=`(5장)도 같은 함수를 씁니다(설아님 확인, 11/23)
  - 하루치 조회는 공용 서비스 함수 `get_daily_intakes(conn, user_id, log_date, *, now=None) -> DailyIntakes`(`app/services/intake_service.py`, 응답 모양 `app/dtos/intake.py`)가 맡고, `GET /intakes`와 `GET /home?date=`(5장)가 같이 부릅니다. `conn`은 Tortoise 연결(`in_transaction()`)입니다. 이 함수가 지난 날짜 `pending` → `missed`를 바꾸므로 커밋은 부른 API가 합니다(두 API 모두 조회지만 커밋함).
  - 필요시 약(`as_needed_items`)은 1차에서 목록만 보여주고 체크하지 않습니다(11/23 확정, 4-9 6). ERD `intake_logs`의 필요시 체크용 칸(`is_as_needed`, `scheduled_time = NULL`)은 2차에 `POST /intakes`를 만들 때 씁니다.
  - 필요시 약은 그날이 복용 기간(시작일 ~ 종료일) 안인 약만 `as_needed_items`에 보여줍니다(5-0 '복용 중'과 같은 종료일 기준). 기간이 끝난 약이 보이면 아직 먹어도 되는 약으로 오해할 수 있어서입니다(12/2 설아님 #147 리뷰).
  - `schedule_check_items`는 `dose_schedules.status = needs_check`인 약입니다. 복용 기록이 없습니다. 오늘만 담고(지난 날짜면 빈 배열) 복용 중인 약만 담습니다(5-0 '복용 중' 기준). 약마다 `reason`으로 홈 화면 처리를 나눕니다(11/23 설아님 확인).

    | `reason` | 뜻 | 홈 화면 | 내려주는 칸 |
    | --- | --- | --- | --- |
    | `meal_unknown` | 식전·식후는 읽었지만 끼니를 모름 | 홈에서 바로 끼니를 고름(11/20 설아·채민 결정) | 공통 칸 + `conditions` |
    | `timing_unknown` | 복용법 자체를 못 읽음 | 끼니를 고르지 않고 안내 카드만 보여 줌. "처방 상세에서 확인하기" → 그 약의 약 상세(C-2)에서 회차마다 `PATCH /dose-conditions/{condition_id}`(6장)로 식전·식후·끼니를 고름 | 공통 칸만(`conditions` 없음) |

  - 공통 칸: `prescription_id`, `prescription_item_id`, `drug_name`, `dose_text`, `condition_summary`, `schedule_status`, `reason`
  - 한 약에 두 `reason`이 섞이면(회차 하나라도 `timing_unknown`) 그 약은 `timing_unknown`으로 내려줍니다. 약 상세(C-2)에서 회차마다 다시 고르게 하기 위함입니다.
  - `meal_unknown`의 `conditions`에는 `needs_check`인 회차만 `dose_no` 순으로 담습니다. 회차의 `reason`은 `create_prescription()`의 `ConditionToConfirm.reason`과 같은 값입니다: `dose_conditions.condition_type`이 `NULL`이면 `timing_unknown`, 식전·식후인데 `meal`이 `NULL`이면 `meal_unknown`. `timing`·`offset_min`은 지금 저장된 값입니다.
  - 홈은 `meal_unknown` 회차마다 `PATCH /dose-conditions/{condition_id}`(6장)를 따로 부릅니다. 끼니만 보냅니다(`{ "meal": "breakfast" }`). 부분 수정이라 보내지 않은 `timing`·`offset_min`은 저장된 값을 그대로 둡니다(6장).
  - 한 약의 회차를 모두 고르면 `recalculate_schedule()`이 시간표와 복용 기록을 만들어 그 약이 `slots`로 옮겨갑니다. 홈은 PATCH 응답 뒤 `GET /home?date=`(5장)를 다시 불러 화면을 갱신합니다.
  - 문구는 서버가 `dose_conditions`로 만든 표시용 값이고, 프론트는 그대로 보여줍니다. `slots` 안의 `condition_label`은 회차 하나의 문구(`아침 식후 30분`)로 `format_condition_label()`이, `as_needed_items`·`schedule_check_items`의 `condition_summary`는 약 한 줄의 문구(`필요시 (하루 최대 3회)`, `1일 2회 아침·저녁 식후 30분`)로 `format_condition_summary()`가 만듭니다. 두 함수는 `app/services/prescription_query.py`에 두고 4·5장이 같이 씁니다(문구 규칙은 5-0, 11/23 민정님 리뷰).

### [PATCH] /api/v1/intakes/{intake_id}
- 설명: 복용 기록을 체크하거나 취소합니다. 그날 복용을 모두 마치면 꽃이 핍니다. (2번 예시를 이어서 확정)
- 인증: 필요
- 관련 요구사항: REQ-MED-005, REQ-MED-016, REQ-MED-017
- 관련 화면: A-2 홈(원형 약통 칸, 체크리스트)
- 관련 테이블: `intake_logs`, `daily_flowers`
- Path / Query: Path `intake_id`(`intake_logs.id`)
- Request Body:

  ```json
  { "status": "taken" }
  ```
  `status`는 `taken`(체크) 또는 `pending`(체크 취소)만 받습니다. `missed`는 서버만 씁니다.
- Response Body (200):

  ```json
  {
    "intake_id": 3021,
    "status": "taken",
    "taken_at": "2026-11-20T18:42:10+09:00",
    "day_summary": { "log_date": "2026-11-20", "done_count": 4, "total_count": 4 },
    "flower": { "bloomed": true, "just_bloomed": true }
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 기록·다른 회원의 기록 → 목록 새로고침 / `INTAKE_EDIT_EXPIRED`(422) 오늘−3일보다 이전 → "3일이 지난 기록은 수정할 수 없어요" / `INTAKE_FUTURE_DATE`(422) 내일 이후 → "아직 오지 않은 날은 체크할 수 없어요" / `VALIDATION_ERROR`(422) `status` 값 오류
- 비고:
  - 오늘 기록을 취소하면 `pending`, 지난 날짜(오늘−1 ~ −3일) 기록을 취소하면 하루가 끝났으므로 `missed`로 저장하고 응답 `status`도 `missed`입니다. 취소하면 `taken_at`은 `null`로 비웁니다.
  - 오늘 기록은 시각 전이어도 체크할 수 있습니다(미리 먹는 경우).
  - 지금과 같은 상태를 다시 보내면 바꾸지 않고 200을 돌려주며 `just_bloomed`는 `false`입니다. 칸을 두 번 눌러도 안전합니다.
  - 꽃: 그날(`log_date`) 회원의 `intake_logs` 중 `is_as_needed = false`인 기록이 모두 `taken`이면 `daily_flowers` 행을 만들고 `just_bloomed: true`, 하나라도 풀리면 그날 행을 지우고 `bloomed: false`입니다.
  - 지난 날짜 수정으로 완료돼도 꽃은 심습니다. 포인트 미지급 규칙(REQ-MED-017 예외)은 포인트가 생기는 2차에 붙입니다.
  - `intake_logs` 갱신과 `daily_flowers` 생성·삭제는 한 트랜잭션으로 처리합니다. ERD의 `daily_flowers (user_id, log_date)` unique 덕분에 동시에 눌러도 꽃이 두 개 생기지 않습니다.
  - `taken_at`은 서버 시각입니다. 같은 상태를 다시 보내면 처음 체크한 시각을 그대로 둡니다.
  - 처음에 회원 행을 잠급니다(`select_for_update`). 마지막 두 칸을 거의 동시에 체크하면 두 요청이 서로의 `taken`을 못 보고 둘 다 꽃을 안 피울 수 있어서, 같은 회원의 체크를 한 줄로 처리합니다(#172 리뷰).
  - 꽃은 아래 `[내부] judge_flower()`(재경님), `day_summary`는 `get_day_summary()`로 채웁니다. 둘 다 필요시 약 기록은 뺍니다. 1차는 필요시 약 체크 기록을 만들지 않습니다(2차).
  - 구현: `app/services/intake_service.py`의 `update_intake()`, 요청·응답 모양은 `app/dtos/intake.py`의 `IntakeUpdateRequest`·`IntakeUpdated`.

### [POST] /api/v1/prescriptions
- 설명: OCR 없이 약을 검색해 처방을 직접 등록합니다. 저장은 `create_prescription()`을 불러 OCR 확정과 같은 경로로 처리합니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-001(1차 축소 범위), REQ-MED-008, REQ-MED-009
- 관련 화면: B-1(직접 입력)
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `intake_logs`, `guides`, `drugs`(조회)
- Path / Query: 없음
- Request Body: 6장 확정 API(`POST /scans/{scan_id}/confirm`)의 Request Body와 같은 모양입니다. OCR에서만 생기는 `line_no`, `raw_text`, `instruction_text`만 없습니다(보내도 무시). B-1 직접 입력과 B-2 확인 화면이 같은 약 줄 폼을 쓸 수 있습니다.

  ```json
  {
    "hospital_name": "다올내과의원",
    "prescribed_date": null,
    "memo": null,
    "drugs": [
      {
        "drug_id": 1024,
        "drug_name": "다올정 10mg",
        "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true },
        "times_per_day": 3,
        "total_days": 30,
        "dosage": {
          "parsed_by": "user",
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30 }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      },
      {
        "drug_id": 2048,
        "drug_name": "새싹캡슐",
        "dose_per_time": { "text": "1캡슐", "min": 1, "max": 1, "unit": "캡슐", "parsed": true },
        "times_per_day": 1,
        "total_days": 30,
        "dosage": {
          "parsed_by": "user",
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": null, "timing": "bedtime", "offset_min": null }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      },
      {
        "drug_id": null,
        "drug_name": "햇살시럽",
        "dose_per_time": { "text": "5mL", "min": 5, "max": 5, "unit": "mL", "parsed": true },
        "times_per_day": 3,
        "total_days": 5,
        "dosage": {
          "parsed_by": "user",
          "as_needed": true,
          "doses": [],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      }
    ]
  }
  ```

  | 필드 | 필수 | 규칙 |
  | --- | --- | --- |
  | `hospital_name` | 선택 | 0~100자. 1차 직접 입력 화면(B-1-3)에는 입력 칸이 없어 보내지 않습니다(병원명·메모 입력은 2차, REQ-MED-001) |
  | `prescribed_date` | 선택 | 직접 입력은 보통 `null` |
  | `memo` | 선택 | 0~500자(직접 입력만). 1차 화면에서는 보내지 않습니다(2차) |
  | `drugs` | 필수 | 1~20개 |
  | `drug_id` | 선택 | `GET /drugs?q=` 검색 결과에서 고른 약. 검색에 없는 약은 `null`로 이름만 저장(6장 `GET /drugs` 안내와 같음). 화면은 "검색 결과가 없어요 → 이름 그대로 저장" 버튼을 OCR과 같게 둡니다(11/23 설아님 확인) |
  | `drug_name` | 필수 | 1~200자. `drug_id`가 있으면 그 약의 `drugs.item_name`으로 저장합니다. 이름에 먹는 약이 아닌 게 확실한 말(점안·점이·점비·주사·연고·스프레이·좌제·좌약·패치·가글)이 있으면 `drug_id`가 없어도 거절합니다("먹는 약만 등록할 수 있어요") |
  | `dose_per_time` | 필수 | 직접 입력은 숫자 하나라 `min = max`(0보다 큰 수, 소수 셋째 자리까지), `unit` 1~10자, `parsed: true`. `text`를 비우면 서버가 `min` + `unit`으로 채웁니다(예: `1정`) |
  | `times_per_day` | 필수 | 1~4. 필요시 약은 하루 최대 횟수 |
  | `total_days` | 필수 | 1~365 |
  | `dosage.parsed_by` | 필수 | 직접 입력은 `user` |
  | `dosage.as_needed` | 필수 | `true`면 `doses`는 빈 배열. 필요시는 약 단위 조건이라 화면에서도 회차별 칩이 아닌 약 단위 '필요 시' 토글로 받습니다(11/23 설아님 확인) |
  | `dosage.doses` | 필수 | `as_needed: false`면 `times_per_day`개, `dose_no`는 1부터 차례로 |
  | `doses[].timing` | 필수 | `after_meal`(식후 n분) / `before_meal`(식전 n분) / `bedtime`(취침 전). 직접 입력은 `null` 불가 |
  | `doses[].meal` | 식전·식후만 | `breakfast / lunch / dinner`. 한 약 안에서 같은 끼니는 한 번만. 취침 전은 `null` |
  | `doses[].offset_min` | 식전·식후만 | 0~120. 취침 전은 `null` |
  | `dosage.cycle` | 필수 | `type`은 1차에 `daily`만. `start_date`(프론트 기본값 오늘)부터 계산한 종료일(시작일 + 총 일수 − 1)이 오늘 이후여야 합니다 |

  직접 입력은 식전·식후마다 끼니를 고르게 해서 '복용 조건 확인 필요'가 생기지 않게 합니다. 1일 3회면 프론트가 아침·점심·저녁을 미리 채워 둡니다.
- Response Body (201):

  ```json
  {
    "prescription_id": 512,
    "source": "manual",
    "status": "active",
    "items": [
      {
        "prescription_item_id": 1301,
        "drug_id": 1024,
        "drug_name": "다올정 10mg",
        "dose_text": "1정",
        "start_date": "2026-11-20",
        "end_date": "2026-12-19",
        "is_as_needed": false,
        "schedule_status": "ok",
        "schedules": [
          { "condition_id": 5001, "dose_no": 1, "dose_time": "08:30", "condition_label": "아침 식후 30분" },
          { "condition_id": 5002, "dose_no": 2, "dose_time": "13:00", "condition_label": "점심 식후 30분" },
          { "condition_id": 5003, "dose_no": 3, "dose_time": "19:00", "condition_label": "저녁 식후 30분" }
        ]
      },
      {
        "prescription_item_id": 1302,
        "drug_id": 2048,
        "drug_name": "새싹캡슐",
        "dose_text": "1캡슐",
        "start_date": "2026-11-20",
        "end_date": "2026-12-19",
        "is_as_needed": false,
        "schedule_status": "ok",
        "schedules": [
          { "condition_id": 5004, "dose_no": 1, "dose_time": "23:00", "condition_label": "취침 전" }
        ]
      },
      {
        "prescription_item_id": 1303,
        "drug_id": null,
        "drug_name": "햇살시럽",
        "dose_text": "5mL",
        "start_date": "2026-11-20",
        "end_date": "2026-11-24",
        "is_as_needed": true,
        "schedule_status": null,
        "schedules": []
      }
    ],
    "conditions_to_confirm": [],
    "uses_default_routine": true,
    "first_intake_at": "2026-11-20T19:00:00+09:00"
  }
  ```
  위 예시는 18:00에 등록한 경우라 첫 복용이 그날 저녁 19:00입니다. `conditions_to_confirm`은 6장 확정 응답과 같은 칸이며, 직접 입력은 끼니를 꼭 고르므로 항상 빈 배열입니다.
- 에러: `VALIDATION_ERROR`(422) → `fields`의 항목 아래에 사유 표시(경로 예: `drugs[0].total_days`, 먹는 약이 아닌 이름은 `drugs[0].drug_name` "먹는 약만 등록할 수 있어요", 2차: 회원 일과로 계산하면 같은 약 두 회차가 같은 시각이면 뒤 회차 `drugs[0].dosage.doses[1].meal` "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요") / `DRUG_NOT_FOUND`(422) 보낸 `drug_id`가 `drugs`에 없음 → 약 다시 검색 / `PRESCRIPTION_ALREADY_ENDED`(422) → 시작일 확인 안내 / (2차, USER-014) `RATE_LIMITED`(429) 데모 회원이 오늘 직접 입력을 3번 함 → "데모에서는 하루 3번까지 직접 입력할 수 있어요" / `DEMO_CLOSED`(429) 데모 전체 하루 AI 사용량 상한
- 비고:
  - `end_date`는 ERD에 칸이 없어 `start_date + total_days − 1`로 계산해서 내려줍니다.
  - `schedule_status`는 ERD `schedule_status`(`ok / needs_check`) 값을 약 단위로 모은 것입니다. 회차 하나라도 `needs_check`이면 `needs_check`, 필요시 약은 시간표가 없어 `null`입니다.
  - 가이드 행 2개(`medication`, `lifestyle`)는 처방과 같은 트랜잭션에서 `generating`으로 만들어지고, 생성 작업은 응답을 보낸 뒤 시작됩니다(7-7). 저장 후 진행 상태는 7-1(`GET /prescriptions/{prescription_id}/guides`)로 확인합니다.
  - 처방 상세 화면용 전체 데이터는 `GET /prescriptions/{prescription_id}`(설아)로 받습니다. 저장 후 프론트는 홈으로 이동합니다(11/20 결정). 등록하자마자 약통에 칸이 생기는 것이 바로 보이고, 가이드는 홈 상단 "가이드를 만들고 있어요" 안내로 알려 줍니다.
  - 건강 프로필이 없을 때의 팝업(REQ-USER-010 예외)은 프론트가 `GET /users/me/health-profile`의 `is_registered`로 판단해 이 API를 부르기 전에 띄웁니다(11/23 설아님 동의, 와이어프레임도 이 기준).
  - 직접 입력은 처방일이 보통 `null`이라, 가이드 목록(7-3)은 처방일이 없으면 등록일(`created_at`)을 "○월 ○일 등록"으로 보여줍니다(11/23 설아님 결정).
  - 저장 버튼 연타로 같은 처방이 두 번 생기지 않게 프론트에서 저장 중 버튼을 막습니다. 서버 쪽 중복 방지(`Idempotency-Key`)는 2차입니다.
  - 1차 범위 밖: 식간·공복·n시간 간격 조건, 매일이 아닌 주기, 복용법 문장 해석(`POST /dosage/parse`), 병용 주의 확인(REQ-MED-007)은 2차입니다.

### [내부] create_prescription()
- 설명: 처방 저장 → 시간표 계산 → 복용 기록 생성 → 가이드 행 생성·작업 등록을 한 트랜잭션에서 처리합니다. OCR 확정과 직접 입력이 모두 이 함수를 불러 저장 로직이 하나로 유지됩니다.
- 관련 요구사항: REQ-OCR-004, REQ-MED-001, REQ-MED-008, REQ-MED-009
- 부르는 곳: `POST /prescriptions`(민정), `POST /scans/{scan_id}/confirm`(채민)
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `intake_logs`, `medical_documents`(OCR일 때 확정 처리), `guides`(`start_guide_generation()`이 생성)
- 위치: `app/services/prescription_service.py` (입력·반환 타입은 `app/dtos/prescription.py`)
- 시그니처 (Tortoise라 부른 쪽의 트랜잭션 연결 `conn`을 받습니다):

  ```python
  async def create_prescription(
      conn: BaseDBAsyncClient,                   # async with in_transaction() as conn
      user_id: int,
      data: PrescriptionIn | dict,               # 6장 확정 API는 body.model_dump(mode="json")
      *,
      source: Literal["ocr", "manual"],          # prescriptions.source
      background_tasks: BackgroundTasks,         # 가이드 생성 작업 등록용(7-7). 요청 핸들러에서 받아 넘김
      medical_document_id: int | None = None,    # OCR 확정일 때만 → prescriptions.document_id
      now: datetime | None = None,               # 테스트용. None이면 현재 KST
  ) -> PrescriptionCreated: ...
  ```
- 입력 형식: 6장 확정 API Request Body와 같은 모양입니다(채민님 제안 수용). 직접 입력도 같은 모양을 씁니다. `timing`·`meal`·`cycle.type`·`parsed_by`는 글자로 받고 허용 값은 `validate_drug_input()`이 검사합니다. OCR 인식 단계에만 나오는 값(`between_meals` 등)이 들어와도 회원이 읽을 사유 문장으로 돌려주기 위해서입니다.

  ```python
  class DoseIn(BaseModel):
      dose_no: int                               # 1부터
      meal: str | None = None                    # breakfast / lunch / dinner
      timing: str | None = None                  # after_meal / before_meal / bedtime. None = 복용 조건 확인 필요
      offset_min: int | None = None

  class CycleIn(BaseModel):
      type: str                                  # 1차는 daily만
      start_date: date

  class DosageIn(BaseModel):
      parsed_by: str                             # rule / user (ERD v2). LLM 해석은 2차(4-8 E9)
      as_needed: bool = False
      doses: list[DoseIn]                        # 필요시 약은 빈 배열
      cycle: CycleIn

  class DosePerTimeIn(BaseModel):
      text: str = ""                             # 직접 입력은 비우면 min + unit으로 채움
      min: Decimal | None = None
      max: Decimal | None = None
      unit: str | None = None
      parsed: bool

  class DrugIn(BaseModel):
      line_no: int | None = None                 # OCR만. 저장하지 않음
      drug_id: int | None                        # 공공데이터에 없는 약은 None
      drug_name: str
      raw_text: str | None = None                # OCR 원문 줄. 있으면 저장
      dose_per_time: DosePerTimeIn
      times_per_day: int | None                  # 1~4. 필요시 약(as_needed)만 None 허용(4-8 E10)
      total_days: int
      instruction_text: str | None = None        # OCR 원문 복용법(예: "식후30분")
      dosage: DosageIn

  class PrescriptionIn(BaseModel):
      hospital_name: str | None = None
      prescribed_date: date | None = None
      memo: str | None = None                    # 직접 입력만
      drugs: list[DrugIn]
  ```
- 입력 → ERD 저장 매핑(필드 이름을 ERD로 바꾸는 곳은 이 함수 한 곳뿐입니다):

  | 입력 | ERD 컬럼 |
  | --- | --- |
  | `hospital_name`, `prescribed_date`, `memo` | `prescriptions` 같은 이름 |
  | `medical_document_id` | `prescriptions.document_id` |
  | `drugs[].drug_id` | `prescription_items.drug_id` |
  | `drugs[].drug_name` | `prescription_items.drug_name_raw` |
  | `drugs[].raw_text` | `prescription_items.source_text` |
  | `dose_per_time.text` | `prescription_items.dose_text` |
  | `dose_per_time.min` | `prescription_items.dose_amount`(`parsed: true`이고 `min = max`일 때만, 아니면 `NULL`) |
  | `dose_per_time.unit` | `prescription_items.dose_unit` |
  | `times_per_day`, `total_days` | `prescription_items` 같은 이름 |
  | `dosage.cycle.start_date` | `prescription_items.start_date` |
  | `doses[].dose_no` | `dose_conditions.slot_no` |
  | `doses[].timing` | `dose_conditions.condition_type`(`None`이면 `NULL` = 확인 필요) |
  | `doses[].meal` | `dose_conditions.meal` |
  | `doses[].offset_min` | `dose_conditions.offset_minutes` |
  | `dosage.as_needed: true` | `dose_conditions` 1행(`slot_no = 1`, `condition_type = as_needed`) |
  | `dosage.parsed_by` | `dose_conditions.parsed_by` 같은 값(`rule` / `user`, 4-8 E9) |
  | `instruction_text` | 그 약 모든 회차의 `dose_conditions.source_phrase` |
  | (함수가 정함) | `time_basis`: 시각을 계산할 수 있으면 `prescription`, 확인 필요면 `needs_check` / `user_confirmed`: `condition_type`이 있으면 `true` |
- 반환:

  ```python
  class PrescriptionCreated(BaseModel):
      prescription_id: int
      items: list[CreatedItem]
      conditions_to_confirm: list[ConditionToConfirm]  # 6장 확정 응답에 그대로 사용
      intake_count: int                          # 만든 intake_logs 수
      first_intake_at: datetime | None
      guide_ids: dict[str, int]                  # {"medication": 9001, "lifestyle": 9002}

  class CreatedItem(BaseModel):                  # POST /prescriptions 응답 items에 그대로 사용
      prescription_item_id: int
      drug_id: int | None
      drug_name: str
      dose_text: str
      start_date: date
      end_date: date                             # start_date + total_days − 1
      is_as_needed: bool
      schedule_status: Literal["ok", "needs_check"] | None  # 필요시 약은 None
      schedules: list[CreatedSchedule]           # condition_id, dose_no, dose_time("08:30" / None), timing, meal, offset_min

  class ConditionToConfirm(BaseModel):
      condition_id: int                          # dose_conditions.id
      prescription_item_id: int
      drug_name: str
      dose_no: int
      reason: Literal["meal_unknown", "timing_unknown"]
  ```
- 처리 순서(한 트랜잭션):
  1. 먼저 회원 행을 잠급니다(`select_for_update`, 다른 행을 넣기 전 외래 키 공유 잠금과의 교착 방지). 입력 검증. 두 API 공통 규칙(약 1개 이상, `drug_name`·`dose_per_time.text` 빈칸 불가, `times_per_day` 1~4(필요시 약만 `None` 가능), `total_days` 1~365, `cycle.type = daily`, `timing` 허용 값, `drug_id`가 있으면 `drugs.is_oral = false`인 약은 거절(먹는 약만, ERD v2), `drug_name`에 먹는 약이 아닌 게 확실한 말(`NOT_ORAL_NAME_SURE`: 점안·점이·점비·주사·연고·스프레이·좌제·좌약·패치·가글)이 있으면 `drug_id`가 없어도 거절(12/2 회의, OCR 매칭이 안 된 줄 포함))을 검사합니다. 약 한 줄 단위 검사는 `validate_drug_input(drug, *, index, manual)`(`app/services/prescription_service.py`)로 뺍니다. `index`는 에러 경로(`drugs[1].total_days`)를 만들 때 쓰고, `manual=True`면 직접 입력 규칙(`POST /prescriptions` 표)까지 검사합니다. `create_prescription()`이 약마다 `manual=(source == "manual")`로 직접 부르므로, 부르는 API는 따로 검사하지 않아도 됩니다. 실패하면 `PrescriptionValidationError(fields)`를 던지고, 부른 API가 `VALIDATION_ERROR`로 바꿉니다. `fields` 경로는 입력 이름(`drugs[1].total_days`)을 씁니다. 보낸 `drug_id`가 `drugs`에 없으면 `DRUG_NOT_FOUND`(422)이고, `is_oral`이 `NULL`(모름)인 약은 막지 않습니다. 직접 입력은 종료일이 오늘보다 앞이면 `PRESCRIPTION_ALREADY_ENDED`(422)이고, OCR은 저장하되 복용 기록이 0개입니다(시작일이 과거여도 저장한다는 6장 합의와 같음).
  2. `prescriptions` 저장(`status = active`)
  3. `prescription_items` 저장
  4. `dose_conditions` 회차별 저장
  5. 시간표 계산 → `dose_schedules` 저장. 1차는 `day_type = weekday` 한 행만 만들고 매일 같은 시각을 씁니다(ERD). 필요시 회차는 행을 만들지 않습니다.
  6. `intake_logs` 생성: 시작일부터 종료일까지 매일 × `status = ok`인 회차, **등록 시각 이후 회차만**(등록 시각과 같은 시각의 회차는 포함. 6장 합의: 시작일이 과거여도 지난 회차는 만들지 않고 종료일은 그대로). `user_id`, `prescription_item_id`, `dose_condition_id`, `log_date`, `scheduled_time`(= `calculated_time`), `dose_text`(스냅샷), `status = pending`. 오늘(`now`의 KST 날짜) 기록이 새로 생기면 `[내부] judge_flower()`로 오늘 꽃을 다시 판정합니다(핀 꽃이 져야 함).
  7. OCR이면 `medical_documents.status = confirmed`, `confirmed_at = now`, `parsed_result`·`masked_lines`·`step = NULL`로 바꿉니다(확정 뒤에는 확인 화면용 값이 필요 없음). 이 함수 혼자서도 안전하도록 **`user_id`가 같고 `status = ocr_done`인 문서만** 바꾸는 조건부 UPDATE이고, 바뀐 행이 없으면(다른 회원의 문서·이미 확정·만료) `DOCUMENT_NOT_READY`(409)를 던져 처방 저장까지 모두 취소합니다. `confirm_scan()`이 먼저 문서를 잠그고 확인하므로 보통은 여기서 걸리지 않습니다(12/01 설아님 #131 리뷰). 6장 처리 순서 ③(문서 상태 `confirmed`)은 여기서 처리됩니다. `medical_documents`에는 `prescription_id` 칸이 없으므로, `GET /scans/{scan_id}`의 `prescription_id`는 `prescriptions.document_id`로 찾습니다.
  8. `start_guide_generation(conn, prescription_id, background_tasks)`(7-7)를 부릅니다. 같은 트랜잭션에서 `guides` 2행을 `generating`으로 만들고 생성 작업을 `background_tasks`에 등록합니다. 반환값 `{"medication": guide_id, "lifestyle": guide_id}`를 `guide_ids`에 담습니다.
  9. flush 후 반환합니다. **커밋은 부른 API가 합니다.** 등록된 가이드 작업은 응답을 보낸 뒤(커밋 뒤) 실행됩니다.
- 시간표 계산 규칙(1차, 규칙 기반이라 같은 입력이면 항상 같은 결과):

  기본 일과: 기상 07:00 / 아침 08:00 / 점심 12:30 / 저녁 18:30 / 취침 23:00

  | `timing`(ERD `condition_type`) | `calculated_time` | `status` | 예 |
  | --- | --- | --- | --- |
  | `after_meal` n분 | 끼니 시각 + n분 | `ok` | 아침 식후 30분 → 08:30 |
  | `before_meal` n분 | 끼니 시각 − n분 | `ok` | 저녁 식전 30분 → 18:00 |
  | `bedtime` | 취침 시각 그대로(몇 분 전인지 임의로 정하지 않음) | `ok` | 23:00 |
  | 필요시(`as_needed`) | `dose_schedules` 행 없음 | - | - |
  | `None`(조건 확인 필요) | `NULL` | `needs_check` | `conditions_to_confirm`에 `timing_unknown` |

  - `meal`이 비어 있을 때: 1일 3회이고 식사 조건이 3개면 `dose_no` 순서대로 아침·점심·저녁, 1일 4회이고 식사 조건 3개 + 취침 전이면 같은 방식으로 채웁니다. 이 경우는 `conditions_to_confirm`에 넣지 않습니다(6장 확정 비고와 같음).
  - 원문에 분이 없는 식전·식후(`아침 식후`)는 인식 단계(6장 표현 사전)가 `offset_min = 30`으로 채워서 넘기므로, 시간표는 위 n분 규칙 그대로 계산합니다(아침 식후 → 08:30, 문구도 `아침 식후 30분`). 이 함수는 분을 채우지 않습니다. 문구는 `아침 식후`인데 시각만 30분 뒤가 되는 일을 막기 위해서입니다.
  - 그래도 `offset_min`이 비어 있는 식전·식후가 오면 끼니 시각 그대로 씁니다(예: 아침 식전 → 08:00, 문구도 `아침 식전`처럼 분 없이, 5-0).
  - 1일 1·2회인데 식전·식후의 `meal`이 비어 있으면 임의로 정하지 않고 `calculated_time = NULL`, `status = needs_check`, `conditions_to_confirm`에 `meal_unknown`으로 넣습니다(REQ-MED-009, 11/20 결정).
  - 한 약에서 회차 하나라도 `needs_check`이면 그 약은 복용 기록을 만들지 않습니다(일부 회차만 체크되는 것을 막기 위함). 모두 고르면 `recalculate_schedule()`이 만듭니다.
  - 끼니 ± n분이 자정을 넘으면 24시간 안으로 돌린 시각을 씁니다(00:10 식전 30분 → 23:40, 23:40 식후 30분 → 00:10). 복용 기록은 그 시각으로 같은 `log_date`에 만들고, 자정을 넘는 일과에서 날짜를 앞뒤로 옮기는 처리는 2차 회원 일과(REQ-MED-011)에서 정합니다(4-10 '하루'). 기본 일과에서는 생기지 않습니다(#250).
  - 2차: 회원 일과(`day_type`별 계산), 간격 조건, 매일이 아닌 주기, 일과로 처방 조건을 지킬 수 없을 때 처리. 30분 묶음은 시간표 계산이 아니라 표시 규칙이라 여기서 다루지 않습니다(1차 홈 표시 묶음은 5장 `GET /home`, 병용 주의 확인 뒤 묶기는 2차).
- 예시: 2026-11-20 18:00에 '1일 3회 식후 30분, 3일'을 등록하면 `calculated_time`은 08:30 / 13:00 / 19:00이고, 복용 기록은 11/20 19:00 1개 + 11/21 3개 + 11/22 3개 = 7개입니다.
- 비고:
  - 시간표 계산은 DB를 쓰지 않는 순수 함수 `calculate_schedule(doses, routine)`로 분리합니다. 단위 테스트(REQ-NFR-015)와 `recalculate_schedule()`, 2차 일과 재계산(REQ-MED-011)에서 그대로 씁니다.
  - 가이드 행까지 같은 트랜잭션이라, 중간에 실패하면 가이드 행을 포함해 모두 되돌려집니다. OCR이면 문서가 `ocr_done`으로 남아 회원이 다시 [저장하기]를 누를 수 있습니다(6장 확정 비고와 같음).
  - 원본 파일 삭제(6장 ④)는 커밋 뒤에 채민님 코드에서 합니다. 파일 삭제는 DB 트랜잭션으로 되돌릴 수 없기 때문입니다.
  - 개인정보 마스킹(REQ-NFR-004)은 OCR 쪽에서 끝낸 값을 넘겨받습니다. `raw_text`도 `parsed_result`와 같은 마스킹이 적용된 값이어야 합니다.

### [내부] recalculate_schedule()
- 설명: 한 약의 복용 조건이 바뀐 뒤 그 약의 시간표와 앞으로의 복용 기록을 다시 만듭니다. 6장 `PATCH /dose-conditions/{condition_id}`가 요청한 함수입니다(이름도 6장을 따름).
- 관련 요구사항: REQ-MED-008, REQ-MED-009(2차 REQ-MED-011 일과 재계산에도 사용)
- 부르는 곳: `PATCH /dose-conditions/{condition_id}`(채민). 2차: 생활 일과 변경
- 관련 테이블: `dose_conditions`, `dose_schedules`, `intake_logs`, `daily_flowers`
- 시그니처:

  ```python
  async def recalculate_schedule(
      conn: BaseDBAsyncClient,                   # Tortoise 연결(in_transaction()), create_prescription()과 같음
      prescription_item_id: int,
      *,
      now: datetime | None = None,
      changed: tuple[int, DoseIn] | None = None,  # 2차: 방금 바꾼 회차의 (condition_id, 바꾸기 전 조건). 처리 순서 5
  ) -> ScheduleRecalculated: ...

  class ScheduleRecalculated(BaseModel):
      prescription_item_id: int
      schedule_status: Literal["ok", "needs_check"]
      dose_times: dict[int, str | None]          # condition_id → "08:30" (needs_check면 None)
      remaining_to_confirm: int                  # 같은 처방에서 아직 needs_check인 회차 수(6장 응답에 사용). meal_skipped 회차는 빼고 셈(2차)
  ```
- 처리 순서:
  1. 먼저 회원 행을 잠그고(`select_for_update`, `PATCH /intakes`와 같은 잠금 순서로 교착 방지), 그 약의 `prescription_items` 행을 잠급니다(`select_for_update`). 같은 약의 회차를 동시에 고쳐도 복용 기록이 두 번 만들어지지 않게 하기 위함입니다.
  2. 그 약의 `dose_conditions`를 읽어 `calculate_schedule()`로 `dose_schedules`(weekday 행)를 갱신합니다. 행이 없으면 만듭니다. 갱신하기 전에, 계산된 시각이 같은 회차가 둘 이상이면 아무것도 바꾸지 않고 `PrescriptionValidationError`(`fields.timing`: "같은 복용 조건이 두 번 있어요")를 던집니다. 같은 약·같은 날·같은 시각 복용 기록은 하나만 만들 수 있어서(`intake_logs` unique)입니다. 2차: 겹친 회차들의 조건(`timing`·`meal`·`offset_min`)까지 같을 때만 이 문장이고, 조건은 다른데 회원 일과로 계산한 시각만 겹치면 "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요"입니다(#304 설아 리뷰 7). 직접 바꾼 시각이 낀 '쓰는 시각'(4-10, `adjusted_time ?? calculated_time`)이 겹치면 "직접 바꾼 복용 시각이 다른 회차와 겹쳐요"이고, 새 weekend 행이 이어받을 평일 조정 시각도 봅니다(#304 재경 리뷰 1). 부른 API는 이를 `VALIDATION_ERROR`(422)로 바꾸고, 트랜잭션이 조건 저장까지 함께 취소합니다(#151 리뷰). 약 행을 잠근 뒤 그 약의 회차를 모두 보고 검사하므로 동시에 고쳐도 빠지지 않습니다.
  3. 그 약의 `intake_logs` 중 지금 이후 회차(실제 복용 일시 ≥ now, 2차는 4-10 '하루'의 복용 일시라 자정 넘은 회차는 다음 날짜로 봄)이면서 `status = pending`인 기록을 지웁니다. 경계는 `create_prescription()`과 같이 지금 시각과 같은 회차도 포함합니다.
  4. 약 전체가 `ok`이면 지금 이후 ~ 종료일 회차를 다시 만듭니다(경계는 3과 같음). 같은 회차(`dose_condition_id`)·같은 날 기록이 **상태와 상관없이** 이미 있거나, 다른 회차라도 같은 날·같은 시각 기록이 이미 있으면 만들지 않습니다. 그래서 오늘 이미 지난 회차가 있으면 오늘은 옛 시각 기록이 그대로 남고, 내일부터 새 시각으로 만들어집니다(이미 먹은 회차·지난 회차가 두 번 생기지 않게). 반대로 오늘 **아직 안 먹은**(`pending`, 지금 이후) 칸을 이미 지난 시각으로 옮기면, 오늘 칸을 새 시각으로 만듭니다. 예: 13:30에 저녁(19:00)을 점심(13:00)으로 바꾸면 오늘 19:00 칸은 지우고 오늘 13:00 칸을 만들어, 점심에 먹은 것을 체크할 수 있고 오늘 회차 수도 줄지 않습니다(#151 채민님 질문). 단, 새 시각이 오늘 남은 다른 칸(지난 `pending`·`taken`·`missed`)과 같으면 같은 시각 기록을 둘 만들 수 없어서, 그 회차의 오늘 칸은 지우지 않고 옛 시각 그대로 둔 채 내일부터 새 시각입니다(지우고 못 만들면 오늘 회차가 줄어듦, #310 설아 리뷰 1). `needs_check`가 남아 있으면 만들지 않습니다. 기록을 만드는 규칙은 `create_prescription()` 6단계와 같은 코드를 씁니다.
  5. (2차) 진료 준비 질문(`routine_conflict`, 4-10 '끼니를 먹지 않는 날'): `changed`로 받은 회차가 일과 종류(평일·주말) 하나라도 **바꾸기 전에는 `meal_skipped`가 아니었다가 이번에 `meal_skipped`가 됐을 때만** 질문을 더합니다. 이미 그랬던 회차나 다른 회차를 고친 경우는 더하지 않습니다(회원이 지운 질문을 다시 만들지 않게, #304 설아 리뷰 6). 그 약에 `meal_skipped` 회차가 하나도 없으면 '해결됨'으로 남깁니다. `changed`를 넘기지 않으면 `meal_skipped` 회차를 모두 새로 생긴 것으로 봅니다.
  6. 오늘 꽃을 다시 판정합니다(`PATCH /intakes`와 같은 `[내부] judge_flower()`). 오늘 회차가 새로 생기면 이미 핀 꽃이 지워질 수 있습니다. 2차: '오늘'은 `routine_today()`와 같은 회원 일과 기준입니다.
  7. 커밋하지 않습니다. `PATCH /dose-conditions`가 조건 변경과 함께 커밋합니다.
- 비고:
  - 6장 요청대로 오늘 이후의 `pending`만 바꾸고 `taken`·`missed`와 지난 기록은 그대로 둡니다.
  - 이미 확인이 끝난 조건을 다시 고칠 때도 같은 함수를 씁니다.
  - 가이드의 `dose_times`는 7-1이 조회할 때 `dose_schedules`에서 다시 읽으므로 이 함수가 가이드를 고칠 필요는 없습니다.
  - `dose_conditions`의 값(`condition_type`·`meal`·`offset_minutes`·`user_confirmed` 등)은 부른 API(`PATCH /dose-conditions`)가 먼저 저장합니다. 이 함수는 저장된 조건을 읽어 시간표와 복용 기록만 맞춥니다.
  - 필요시 약은 시간표가 없어서 아무것도 바꾸지 않고 `schedule_status = "ok"`, `dose_times = {}`를 돌려줍니다.
  - `ScheduleRecalculated`는 `app/dtos/prescription.py`, 함수는 `app/services/prescription_service.py`에 둡니다.

### [내부] judge_flower()
- 담당: 재경 (함수·테스트 #172. 이 항목은 4장에서 부르는 곳이 많아 민정 구역에 둡니다)
- 설명: 그날 복용 기록을 보고 꽃(`daily_flowers`)을 피우거나 지웁니다.
- 관련 요구사항: REQ-MED-017, REQ-MED-018, REQ-MED-019
- 부르는 곳: `PATCH /intakes`(민정), `recalculate_schedule()` 5단계, `create_prescription()` 6단계(오늘 기록이 생기면 부름)
- 관련 테이블: `intake_logs`(읽기), `daily_flowers`, `garden_profiles`(`longest_streak` 쓰기)
- 시그니처:

  ```python
  async def judge_flower(
      conn: BaseDBAsyncClient,   # 부른 쪽 트랜잭션
      user_id: int,
      log_date: date,
  ) -> FlowerJudged: ...

  class FlowerJudged(BaseModel):   # PATCH /intakes 응답의 flower 칸과 같은 모양
      bloomed: bool
      just_bloomed: bool           # 이번 호출로 새로 피었을 때만 true
  ```
- 처리 순서:
  1. 그날 회원의 `intake_logs` 중 `is_as_needed = false`인 기록의 상태를 읽습니다.
  2. 쉼표(`is_rest_day = true`)가 이미 적용된 날이면 행을 지우거나 덮어쓰지 않고 그대로 두고 `bloomed: false`, `just_bloomed: false`입니다. 그 외(`is_rest_day = false` 또는 행 없음)는 기록이 0건이거나 하나라도 `taken`이 아니면 그날 `daily_flowers` 행을 지우고 `bloomed: false`, `just_bloomed: false`입니다.
  3. 판정할 때마다 `garden_profiles.longest_streak`을 `today` 이하 전체 기록으로 다시 계산해 저장합니다. 행이 없고 값이 0이면 만들지 않습니다(REQ-MED-018).
- 비고:
  - 부르는 쪽이 다른 행보다 먼저 회원 행을 잠근 뒤 부릅니다(`PATCH /intakes`·`create_prescription()`·`recalculate_schedule()` 비고). 동시에 체크해도 판정이 서로의 `taken`을 보게 하고, 잠금 순서 차이로 인한 교착을 막기 위함입니다.
  - 함수는 `app/services/intake_service.py`, `FlowerJudged`는 `app/dtos/intake.py`에 둡니다.

### 4-8. ERD 대조 결과

PR된 `daol_erd_phase1.dbml`과 맞춘 결과입니다.

| 위치 | 이 섹션에서 쓰는 이름 | ERD |
| --- | --- | --- |
| 약관 동의 종류 | `terms / privacy / sensitive_health` | `consent_type` 그대로 |
| 건강 프로필 | `is_pregnant_or_nursing`, `drinks_per_week` 등 | `health_profiles` 그대로 |
| 기저질환 | `condition_code`(`heart / kidney / liver` 등), `condition_text`, '없음'은 빈 배열 | `user_conditions` 그대로(없음 = 행 없음) |
| 처방 입력 | 6장 확정 API와 같은 모양(`drugs[]`, `dose_per_time`, `dosage.doses[]`) | `create_prescription()` 매핑표에서 ERD 이름으로 바꿔 저장 |
| 처방 저장 응답 | `source`, `status`, `schedule_status`(`ok / needs_check`), `is_as_needed` | `prescriptions`, `schedule_status` 그대로 |
| 복용 기록 | `log_date` + `scheduled_time`(스냅샷) | `intake_logs` 그대로. 일시(`scheduled_at`) 칸은 없음 |
| 가이드 상태 | 처방 저장 응답에 넣지 않고 7-1로 조회 | `guides` 종류별 2행 |
| 내 정보 | `talk_message_agreed` 없음 (`profile_image_url`은 2차 7-F에서 추가) | 1차 ERD에 칸 없음 |
| 약관 동의 | 약관 버전 없음 | 1차 ERD에 칸 없음 |

ERD 쪽에 제안할 것(ERD 담당자 확인):

| No | 테이블 | 제안 | 이유 |
| --- | --- | --- | --- |
| E1 | `users` | `gender`에 enum(`male / female`) 추가 | 지금은 `varchar(10)`이라 값이 정해져 있지 않음 |
| E2 | `users` | ✅ 2차로 미룸. 1차는 기본 아바타만 보여 줌(11/23 설아, 요구사항 USER-002·와이어프레임 반영 완료). ... 2차 내 정보 화면 때 `profile_image_url varchar(500)` 추가, 12/15 7-F에서 추가(#293) | REQ-USER-002·008에 ...
| E3 | `user_consents` | `terms_version varchar(20)` 추가 | 약관이 바뀌었을 때 어느 버전에 동의했는지 남겨야 함. 지금은 (회원, 종류) unique라 다시 동의하면 이력도 덮어씀 |
| E4 | `consent_type` | ✅ 1차는 카카오 동의 항목에서 `talk_message`를 빼기로 함(11/23 설아). 1차 enum은 그대로 두고, 2차 알림 때 enum에 추가 | 알림이 2차이고, 요구사항에도 동의 안 한 회원은 알림 설정에서 추가 동의를 받게 되어 있음 |
| E5 | `dose_conditions` | `interval_hours` 칸 정리(1차 `dose_condition_type`에 간격 값이 없음) | 1차에서 쓰지 않는 칸. 6장도 간격을 1차에서 뺌 |
| E6 | `intake_logs` | `(prescription_item_id, log_date, scheduled_time)` unique는 필요시 기록(`scheduled_time = NULL`)에서 PostgreSQL이 NULL끼리 다르게 봐 여러 행이 허용됨. 의도대로라면 note에 적어 두기 | 필요시 약을 하루 여러 번 체크하는 데 필요 |
| E7 | `chat_messages` | note의 `counts_toward_quota` 칸이 테이블에 없음 | 하루 사용량(CHAT-006)이 2차라 2차에 추가해도 됨 |
| E8 | `guides` | ✅ `guide_status`에 `failed` 추가, 실패해도 행 유지(11/20 반영) | 7장 요청 |
| E9 | `parsed_by` | ✅ ERD v2대로 1차는 `rule / user`만 씀. 6장도 1차 LLM 복용법 해석을 빼고 같은 값으로 맞춤(채민님 6장 PR). enum 추가 없음(`llm`은 2차) | 6장과 ERD 값이 달랐음 |
| E10 | `prescription_items` | ✅ `times_per_day`를 NULL 허용으로 바꿈(11/23). 필요시 약만 `NULL` 가능하고, 직접 입력은 지금처럼 하루 최대 횟수를 받음. 공통 테이블 마이그레이션에 반영 | 처방전에 '필요시'만 적힌 약을 저장할 수 없음 |
| E11 | `chat_messages` | ✅ `check_result jsonb` NULL 허용 추가(11/23 채민·유정 동의). `check_full()` 반환값을 그대로 저장: 걸림 `{"passed": false, "types": ["forbidden"], "rules_version": "verify_rules_v1"}`, 통과 `{"passed": true, "types": [], "rules_version": "verify_rules_v1"}`, 검사를 안 했거나 오류면 `NULL`(오류여도 답변은 막지 않음), 회원 질문 행은 항상 `NULL`. 6-4의 `verify_status`·`flagged` 제안은 채민님이 `check_result`로 바꿈. `verify_status`는 2차 정정 안내(VERI-007) 때 다시 논의. → 7-6 비고에서 정함(12/17, VERI-007). 공통 테이블 마이그레이션에 반영 | 칸 하나만 추가하면 되고, 걸린 종류·규칙 버전이 남아 변경 권유 빈도를 볼 수 있음 |

### 4-9. 확인할 것

| No | 확인할 것 | 이 문서의 제안 | 같이 볼 사람 |
| --- | --- | --- | --- |
| 1 | ✅ 첫 로그인 응답의 `is_profile_completed` | 로그인·`GET /users/me` 응답에 넣었습니다. `false`이면 추가 정보 입력 화면으로 보내고, 그 전에는 다른 API가 `PROFILE_REQUIRED`입니다. 프론트는 앱 시작 때 `GET /users/me`로 라우팅(11/23) | 설아 |
| 2 | 리프레시 토큰 쿠키와 동시 재발급 | 동시 재발급: ✅ 프론트 single-flight(11/23). 쿠키: ✅ Nginx가 화면과 API를 같은 주소로 내보내서 `SameSite=Lax` 퍼스트파티 쿠키, CORS credentials 불필요(4-1, ARCHITECTURE D2, 11/27) | 설아 · 민정 |
| 3 | ✅ 건강 프로필 값 | 7-6 프롬프트에 4장 응답 이름을 그대로 쓰기로 함(11/20) | 유정 |
| 4 | ✅ '최근 3일'의 범위 | 오늘−3일 ~ 오늘(4일치)(11/23) | 설아 |
| 5 | ✅ 지난 날짜 `pending` → `missed` 처리 | 조회·체크 때 갱신. `GET /home?date=`도 같은 함수를 씀(11/23) | 설아 |
| 6 | ✅ 필요시 약 체크 | 1차는 목록만으로 확정. `POST /intakes`는 만들지 않음(11/23) | 설아 |
| 7 | ✅ `intake_logs` 생성 시점 | 확정·등록 시각 이후 회차부터, 시작일이 과거여도 지난 회차는 만들지 않고 종료일은 그대로(6장 합의) | 채민 |
| 8 | ✅ `create_prescription()` 입력 형식 | 6장 확정 API Request Body 모양을 채택하고, ERD 이름으로는 매핑표에서 바꿔 저장합니다. 직접 입력도 같은 모양 | 채민 |
| 9 | ✅ 조건을 고른 뒤 재계산 | `recalculate_schedule(prescription_item_id)`(6장 이름) 명세 추가. 오늘 이후 `pending`만 바꾸고 `taken`·`missed`는 유지 | 채민 |
| 10 | ✅ 처방 약 ID 이름 | `prescription_item_id`로 통일. 5번 섹션의 `prescription_drug_id`는 설아님이 5장 PR에서 바꿈(11/23) | 설아 |
| 11 | ✅ 복용 조건 ID 이름 | 6장대로 `condition_id`(= `dose_conditions.id`)를 씁니다 | 채민 |
| 12 | ✅ 처방 응답의 `schedule_status` | 약 단위로 `ok / needs_check / null(필요시)`. 처방 상세 응답도 같은 값(11/23) | 설아 |
| 13 | 만 14세 미만 가입 | 개인정보보호법상 만 14세 미만은 법정대리인 동의가 필요합니다. 1차는 추가 정보 입력에서 만 14세 미만이면 `VALIDATION_ERROR`로 막습니다(`POST /users/me/profile`에 반영). 설아님 동의(11/23), 채민·유정님 의견 없으면 확정 | 전원 |
| 14 | ✅ `VALIDATION_ERROR`의 `fields` 형식 | `{ "필드 경로": "사유 문장" }`. 1-1에 반영했습니다(11/20) | 전원 |
| 15 | ERD 수정 제안 E1~E11 | 4-8 표. ✅ E2·E4·E8·E9·E10·E11 결정(11/23). E1·E3·E5·E6·E7은 ERD 담당 확인 | ERD 담당 |
| 16 | ✅ 가이드 행이 없는 경우 | 가이드 행을 `create_prescription()` 트랜잭션 안에서 만들어 처방이 있으면 행도 있음. 그래도 없으면 7-1이 `failed`로 내려줌(7-1, 7-7) | 유정 |
| 17 | `start_guide_generation()`에 DB 세션 인자 | 같은 트랜잭션에서 `guides` 행을 만들려면 요청의 세션을 넘겨받아야 합니다. 7-7 시그니처를 `start_guide_generation(db, prescription_id, background_tasks)`로 바꾸는 안 | 유정 |
| 18 | ✅ 직접 입력에서 공공데이터에 없는 약 | 직접 입력도 `drug_id: null` 저장 허용. 화면에 "검색 결과가 없어요 → 이름 그대로 저장" 버튼을 OCR과 같게 둠(11/23) | 설아 |
| 19 | 업로드 장 수·OCR 호출 제한(6장 질문) | 제안값(한 번에 10장, 회원당 하루 20회)에 동의합니다. CLOVA OCR의 PDF 1회 10페이지와도 맞습니다 | 채민 |
| 20 | `GET /drugs` 응답(6장 질문) | 자동완성의 `{"items": [...]}`는 1번 '목록' 규칙의 예외로 1번에 적었습니다. 응답 칸 이름은 ERD `drugs` 컬럼(`item_name`, `ingredient_name`, `company`)에 맞추는 안 | 채민 |
| 21 | ✅ 문서 진행 상태(6장 질문) | ERD `document_status` + 로딩 문구용 `step`에 동의합니다(1-2와 맞음) | 채민 · 설아 |
| 22 | 커밋 위치와 문서 상태 변경 | `create_prescription()`·`recalculate_schedule()`은 커밋하지 않고 부른 API가 커밋합니다. 문서 `confirmed` 처리는 `create_prescription()` 안에서 하므로 6장 처리 순서 ③은 이 함수가 대신합니다. 함수 인자 이름은 6장대로 `medical_document_id` | 채민 |
| 23 | ✅ 홈의 '복용 시간 확인 필요' 약 | 홈에서 바로 끼니를 고름(11/20 설아·채민). `GET /intakes`의 `schedule_check_items`에 회차별 `conditions`(`condition_id`, `dose_no`, `reason`, `timing`, `offset_min`) 추가, 회차마다 `PATCH /dose-conditions` 호출. `timing_unknown`은 안내 카드만 보여 주고 약 상세(C-2)로 보내 거기서 회차마다 `PATCH /dose-conditions`(6장)로 고르며, `conditions` 없이 `reason`·`prescription_id`·`prescription_item_id`를 내려줌(11/23 설아) | 설아 · 채민 |
| 24 | ✅ 약 수정 API(`PATCH /prescription-items`) 1차 제외 | 1차에서 만들지 않음(11/23 채민·설아). '복용 조건 확인 필요' 약은 처방전에서 횟수를 읽었으므로 회차마다 `PATCH /dose-conditions`(6장)로 고르면 됩니다. 약 상세(C-2)도 `PATCH /dose-conditions`를 씁니다. 확인이 끝난 약의 복용법 수정(REQ-MED-004·010)은 2차 | 설아 · 채민 |
| 25 | ✅ 요일별 일과(`mon`~`sun`) 시점 | 12/18 뒤로. requirements USER-013 비고에 남김(12/15 설아) | 설아 |
| 26 | ✅ 주말 일과가 없을 때 | 주말 → 평일 → 기본값. `weekend` 행 없이 평일 행을 씀, 평일 회차 조정은 주말에도 적용(`applies_to`). ERD 노트 두 곳 고침(12/15 설아) | 설아 |
| 27 | ✅ 직접 조정 경고 기준 | '같은 시각 422, 순서 뒤바뀜 경고'(12/15 설아 제안, 유정 동의: 약마다 간격이 4·6~8·8·12시간 등으로 달라 공통 기준이 없음). '처방 간격보다 짧음'은 `interval_hours`가 생기면 다시 봄. `adjust_warning` 값 `interval_shortened` → `order_changed`로 ERD 노트도 고침 | 유정 · 설아 |
| 28 | ✅ 진료 준비 질문 연결 | `add_auto_question()`·`resolve_questions_for_item()`(7-E), 풀리면 지우지 않고 '해결됨'(12/15 재경). #279 머지 뒤 연결 | 재경 |
| 29 | ✅ 홈·처방 상세 칸 | 약마다 `schedule_id`·`is_adjusted`만, `calculated_time`은 미리 보기에서만(12/15 설아) | 설아 |
| 30 | ✅ 알림 시각 | NOTI-005는 `intake_logs.scheduled_time` 기준. 재계산·조정 때 이 값을 조정 시각 ?? 계산 시각으로 채움(12/15 설아) | 설아 |
| 31 | ✅ 하루 기준 공용 함수 | `[내부] routine_today()`. 화단·순응도·연속 기록·포인트·알림의 `kst_today()`를 각자 바꿈(12/15 설아·재경) | 전원 |
| 32 | ✅ '먹지 않음'으로 확인이 필요한 약의 복용 기록 | `meal_skipped` 회차만 빼고 나머지 회차는 기록을 만듦. `meal_unknown`·`timing_unknown`은 1차 규칙 그대로(12/15 설아, requirements MED-009 비고) | 설아 |
| 33 | ✅ 첫 처방 뒤 일과 입력 팝업 범위 | 12/18에 넣음. 처방 확정 뒤 '내 처방 1개 + `uses_default_routine: true`'면 팝업 → [입력하기] E-2 / [나중에 하기] 닫기. 새 API·플래그 없음(12/15 설아) | 설아 |
| 34 | ✅ 처방 삭제 뒤 지난 날 집계 | 지난 날 꽃·포인트는 그대로, 지난 날 done/total과 순응도·통계는 지운 기록만큼 바뀜(4-11). 놓친 기록이 많은 처방을 지우면 순응도가 올라갈 수 있음(알려진 한계, 12/15 채민) | 채민 · 재경 |
| 35 | ✅ 처방 수정과 `is_outdated` | 4-11은 `is_outdated`를 켜지 않음. 1회 용량·복용 일수는 7-1 `how_to_take`가 조회 때마다 지금 처방으로 만들고, 저장된 가이드 내용은 약 원문만 보고 만들어서 다시 만들어도 같음. `is_outdated`는 약 목록이 바뀌는 경우(지금 범위 밖)를 위해 남김(#294 채민 리뷰, 설아 동의) | 유정 · 채민 |

### 4-10. 2차 생활 일과·시간표 공통 규칙

2차 API(`GET·PUT /users/me/daily-routines`, `POST /users/me/daily-routines/preview`, `PATCH /dose-schedules/{schedule_id}`)와 기존 시간표 함수(`create_prescription()`, `recalculate_schedule()`), 다른 섹션이 같이 따르는 규칙입니다.

- **일과 고르기**: 날짜마다 아래 순서로 일과를 고릅니다(ERD `daily_routines`).
  1. 토·일이면 `weekend`, 없으면 `weekday`
  2. 그 외 요일은 `weekday`
  3. 행이 없으면 기본 일과(기상 07:00 / 아침 08:00 / 점심 12:30 / 저녁 18:30 / 취침 23:00), `uses_default_routine: true`
  - 요일별 값(`mon`~`sun`, 교대 근무자)은 12/18 뒤로 미룹니다(12/15 설아). 생기면 1번 앞에 "그 요일 값"을 더합니다.
  - 공휴일은 따로 보지 않습니다.
- **시간표 행**: 주말 일과가 없으면 `weekend` 행을 만들지 않고 주말에도 `weekday` 행을 씁니다. 주말 일과가 있으면 회차마다 `weekday`·`weekend` 두 행을 둡니다. 계산은 1차 `calculate_schedule(doses, routine)`을 일과마다 부릅니다.
- **쓰는 시각**: `adjusted_time`(직접 조정, MED-010)이 있으면 그 값, 없으면 `calculated_time`. 복용 기록을 만들거나 다시 만들 때 `intake_logs.scheduled_time`에 이 값을 넣습니다. 홈·체크리스트·알림(NOTI-005)은 `intake_logs.scheduled_time`을 씁니다(일과를 바꾼 날 '내일부터'로 정해진 회차도 홈과 알림이 같은 시각이 되게, 12/15 설아).
- **하루(`log_date`)**: 기상부터 다음 기상 전까지를 하루로 보되, 날짜 `D`와 `D+1`을 나누는 **경계는 `D` 일과의 취침과 `D+1` 일과의 기상 사이 가운데**입니다(기본 일과 03:00, 취침 00:30·기상 06:30이면 03:30). 식전 약이 기상보다 이를 수 있어서입니다(기상 07:00·아침 07:20·식전 30분 → 06:50, 12/15 설아 결정, #294 리뷰).
  - 경계 = (취침 + 다음 기상) ÷ 2. 취침이 기상보다 이른 시계 시각이면(자정 넘김) 취침에 24시간을, 다음 기상에는 늘 24시간을 더해 계산합니다. 취침은 `D`에 쓰는 일과(토·일이면 주말 일과), 다음 기상은 `D+1`에 쓰는 일과로 정합니다. 예: 주말 취침 03:00·평일 기상 06:00이면 일→월 경계는 04:30이라, 월 06:30 아침 회차는 월요일입니다(주말 일과만 보면 07:00, #304 설아 리뷰). 취침이 다음 기상보다 늦으면(주말 취침 06:00·평일 기상 05:30) 경계는 취침 시각입니다. 앞 날 취침 회차가 시각 전에 놓침이 되지 않게 하려는 것으로, 다음 날 첫 회차(05:30)는 그동안 '늦음'으로 보이지만 그날 칸에서 체크할 수 있습니다(#335 설아 리뷰).
  - 경계보다 이른 시각(예: 취침 00:30)은 **앞 날짜의 `log_date`**로 기록합니다.
  - 실제 복용 일시 = `log_date` + 시각, 시각이 `log_date` 일과만으로 구한 경계(그 일과의 취침과 기상 사이 가운데)보다 이르면 +1일. 시간표를 그날 일과로 계산하므로 앞뒤 날 일과를 섞지 않습니다(주말 취침 03:00·기상 11:00, 평일 기상 06:00·취침 23:00이면 일→월 경계는 04:30이지만, 월요일 회차를 04:00으로 조정하면 월요일 일과로는 월 04:00입니다. 섞으면 화 04:00으로 밀림, #335 설아 리뷰). 하루 목록 정렬, '지난 회차' 판단, `pending` → `missed`, 다음 복용(`next_dose`)이 이 일시를 씁니다.
  - 한계: 평일↔주말이 바뀌는 날, 앞 날 회차를 경계 뒤로 직접 조정하면 경계에서 놓침이 됩니다(지난 날짜에서 체크 가능). 예: 주말 취침 03:00·평일 기상 06:00이면 일→월 경계가 04:30이라, 일요일 회차를 05:00으로 조정하면 복용 일시는 월 05:00이지만 04:30에 오늘이 월요일이 됩니다. 일과가 서로 겹치는 날이라 경계 하나로는 다 맞출 수 없습니다(#335 설아 리뷰).
  - 같은 약 회차끼리 비교(같은 시각 422, `order_changed`)도 시계 시각이 아니라 **경계부터 잰 분**으로 합니다(저녁 식후 00:10은 시계로는 아침보다 앞이지만 같은 날의 마지막 회차).
  - 지금이 어느 날인지는 `[내부] routine_today()`로 구합니다.
  - **기본 일과에서도 바뀝니다**: 00:00~03:00은 '어제'입니다. 1차는 자정에 어제 `pending`이 `missed`가 됐지만, 2차부터는 03:00(경계)에 바뀝니다. 홈 날짜, `next_dose`, 꽃 판정, 수정 가능 기간(오늘−3일)의 '오늘'도 같습니다.
- **사용량 상한은 일과와 상관없이 KST 0시 기준입니다**(`app/core/utils/kst.py` `kst_day_start()`): 처방 인식 하루 20회(6장), 챗봇 50개(7-6), 가이드 다시 만들기 3회(7-2-1), 알약 확인 20회(7-C). `routine_today()`로 바꾸지 않습니다(회원마다 하루가 달라지면 새벽에 상한이 안 풀려 보임, #294 채민 리뷰).
- **끼니를 먹지 않는 날**: 식전·식후 회차의 끼니가 그 일과에서 '먹지 않음'(`NULL`)이면 시각을 임의로 정하지 않고 `calculated_time = NULL`, `status = needs_check`로 둡니다(REQ-MED-009 2차 예외). 세 끼 모두 먹지 않음도 같습니다(REQ-USER-013 예외).
  - 화면용 사유는 `meal_skipped`입니다. `meal_unknown`(처방에 끼니가 없음)과 달리 회원이 끼니를 골라도 풀리지 않으니, 홈에서는 끼니 버튼 대신 "약사·의사에게 복용 시간을 확인해 주세요"를 보여 줍니다.
  - 진료 준비 질문(`reason = routine_conflict`)을 `add_auto_question()`(7-E, 재경)으로 추가합니다. 일과를 고쳐 조건을 지킬 수 있게 되면 `resolve_questions_for_item(..., reasons=[routine_conflict])`로 '해결됨'으로 남깁니다(지우지 않음, 12/15 재경).
  - 복용 기록: `meal_skipped` 회차만 기록을 만들지 않고, 같은 약의 나머지 회차는 기록을 만듭니다(체크리스트·꽃에 들어감). 끼니가 안 적힌 경우(`meal_unknown`·`timing_unknown`)는 홈에서 고르면 풀리므로 1차 규칙(11/22, 한 회차라도 확인 필요면 그 약은 기록을 만들지 않음)을 그대로 씁니다(12/15 설아).

### [내부] routine_today()
- 설명: 회원의 일과 기준으로 지금이 어느 날(`log_date`)인지 돌려줍니다. 지금 시각이 어제와 오늘의 경계(어제 일과의 취침과 오늘 일과의 기상 사이 가운데, 4-10 '하루') 전이면 어제, 아니면 오늘입니다.
- 관련 요구사항: REQ-USER-013, REQ-MED-005
- 부르는 곳: 4장(`GET·PATCH /intakes`, 시간표 함수), 5장 `GET /home`(설아), 7-A 화단·연속 기록(재경), 순응도·포인트(설아·채민), 알림(NOTI-005, 설아). 지금 `kst_today()`를 쓰는 곳을 각자 바꿉니다(12/15 설아·재경).
- 시그니처:

  ```python
  async def routine_today(conn: BaseDBAsyncClient | None, user_id: int, now: datetime) -> date: ...
  def routine_for(routines: Routines, day: date) -> Routine: ...  # DB 없이 날짜의 일과 고르기
  ```
- 비고: 일과가 없으면 기본 일과(취침 23:00·기상 07:00 → 경계 03:00)로 계산합니다.

### [GET] /api/v1/users/me/daily-routines
- 설명: 생활 일과를 조회합니다. 입력 전이면 404가 아니라 기본 일과 값과 `uses_default_routine: true`를 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-USER-013
- 관련 화면: E-2 건강 프로필(생활 일과 섹션), 첫 처방 뒤 생활 일과 입력 팝업
- 관련 테이블: `daily_routines`
- Path / Query: 없음
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "uses_default_routine": false,
    "routines": {
      "weekday": { "wake_time": "06:30", "breakfast_time": null, "lunch_time": "12:00", "dinner_time": "19:00", "sleep_time": "00:30" },
      "weekend": { "wake_time": "08:00", "breakfast_time": "09:00", "lunch_time": "13:00", "dinner_time": "19:00", "sleep_time": "23:30" }
    },
    "updated_at": "2026-12-16T21:10:00+09:00"
  }
  ```
  입력 전이면 `routines.weekday`에 기본 일과, `routines.weekend: null`, `updated_at: null`입니다. 주말을 따로 입력하지 않았으면 `weekend: null`(평일 값을 씀)이고, 화면의 '평일/주말 따로' 토글을 끈 상태로 보여 줍니다.
- 에러: `UNAUTHORIZED`(401) → 재발급
- 비고:
  - 시각은 `"HH:MM"`(KST)입니다. 끼니 `null` = '먹지 않음'.
  - 첫 처방 뒤 팝업(REQ-USER-013, 12/18 범위): 처방 확정 뒤 '내 처방 1개 + `uses_default_routine: true`'면 띄웁니다. [입력하기]는 E-2로, [나중에 하기]는 저장하지 않고 닫습니다(4-9 33).

### [POST] /api/v1/users/me/daily-routines/preview
- 설명: 일과를 저장하기 전에, 그 일과로 바뀌는 복용 시각을 계산해 돌려줍니다. DB는 바꾸지 않습니다(REQ-MED-011 '변경 전후 팝업').
- 인증: 필요
- 관련 요구사항: REQ-MED-011, REQ-USER-013
- 관련 화면: E-2 [저장] → 변경 전후 팝업
- 관련 테이블: `daily_routines`, `dose_conditions`, `dose_schedules`(읽기)
- Path / Query: 없음
- Request Body: `PUT /users/me/daily-routines`의 `routines`와 같습니다.
- Response Body (200):

  ```json
  {
    "changes": [
      {
        "schedule_id": 9001,
        "prescription_item_id": 502,
        "drug_name": "다이아벡스정500밀리그램",
        "dose_no": 1,
        "day_type": "weekday",
        "timing": "after_meal",
        "meal": "breakfast",
        "offset_min": 30,
        "before_time": "08:30",
        "after_time": null,
        "after_status": "needs_check",
        "reason": "meal_skipped",
        "adjusted_time": null,
        "use_calculated_id": 9001
      },
      {
        "schedule_id": 9003,
        "prescription_item_id": 502,
        "drug_name": "다이아벡스정500밀리그램",
        "dose_no": 3,
        "day_type": "weekday",
        "timing": "after_meal",
        "meal": "dinner",
        "offset_min": 30,
        "before_time": "19:00",
        "after_time": "19:30",
        "after_status": "ok",
        "reason": null,
        "adjusted_time": "20:00",
        "use_calculated_id": 9003
      }
    ]
  }
  ```
  - `changes`: 복용 중인 약 중 계산된 시각이나 상태가 바뀌는 회차만 담습니다. 비어 있으면 팝업 없이 바로 `PUT`을 부릅니다.
  - `before_time`: 지금 쓰는 시각(조정값이 있으면 조정값), `after_time`: 새 일과로 계산한 시각(`needs_check`면 `null`). 계산값(`calculated_time`)은 이 API에서만 보여 줍니다(12/15 설아).
  - `adjusted_time`이 있는 회차는 "직접 조정한 시각 20:00 / 새 계산 19:30"을 나란히 보여 주고 회원이 고르게 합니다(REQ-MED-011). 새 계산을 고른 회차의 `use_calculated_id`를 `PUT`의 `use_calculated`에 담습니다.
  - `use_calculated_id`: 이 회차에서 새 계산을 고르면 `PUT`의 `use_calculated`에 넣을 id입니다. 보통 `schedule_id`와 같고, 평일 행의 조정값을 따르는 `weekend` 회차(주말 일과를 처음 넣어 생기는 행, 주말 일과를 꺼서 지워질 행)는 같은 회차 평일 행의 id입니다. 그래서 그 주말 회차는 평일 회차와 같이 정해집니다(#338 설아 리뷰).
  - 주말 일과를 처음 입력하면 `weekend` 행이 아직 없어서 `schedule_id: null`, `day_type: "weekend"`이고, `before_time`은 지금 주말에 쓰는 평일 시각입니다. 평일 행에 조정값이 있으면 `adjusted_time`에 그 값(주말 행에 복사될 값)을 넣고, `use_calculated_id`는 같은 회차 평일 행의 id입니다. 이 id를 `use_calculated`에 담으면 주말 행도 새 계산값을 씁니다(#294 설아 리뷰).
  - 주말 일과를 지우면(`weekend: null`) 없어질 `weekend` 행도 주말에 쓰게 될 평일 계산과 다르면 담습니다. `schedule_id`는 지워질 주말 행, `day_type: "weekend"`, `before_time`은 지금 주말에 쓰는 시각, `after_time`·`adjusted_time`은 주말에 쓰게 될 평일 값, `use_calculated_id`는 같은 회차 평일 행의 id입니다.
- 에러: `VALIDATION_ERROR`(422) → `PUT`과 같은 규칙(순서, 같은 시각), 칸 표시

### [PUT] /api/v1/users/me/daily-routines
- 설명: 생활 일과를 저장하고, 복용 중인 모든 약의 시간표와 앞으로의 복용 기록을 서버가 다시 계산합니다. 보낸 내용으로 전체를 바꿉니다.
- 인증: 필요
- 관련 요구사항: REQ-USER-013, REQ-MED-011
- 관련 화면: E-2 건강 프로필, 첫 처방 뒤 팝업, 변경 전후 팝업 [적용]
- 관련 테이블: `daily_routines`, `dose_schedules`, `intake_logs`, `daily_flowers`, `visit_questions`
- Path / Query: 없음
- Request Body:

  ```json
  {
    "routines": {
      "weekday": { "wake_time": "06:30", "breakfast_time": null, "lunch_time": "12:00", "dinner_time": "19:00", "sleep_time": "00:30" },
      "weekend": { "wake_time": "08:00", "breakfast_time": "09:00", "lunch_time": "13:00", "dinner_time": "19:00", "sleep_time": "23:30" }
    },
    "use_calculated": [9003]
  }
  ```

  | 칸 | 규칙 |
  | --- | --- |
  | `routines.weekday` | 필수 |
  | `routines.weekend` | `null`이면 주말 행을 지우고 주말에도 평일 값을 씀 |
  | `wake_time`, `sleep_time` | 필수, `"HH:MM"` |
  | `breakfast_time`, `lunch_time`, `dinner_time` | `"HH:MM"` 또는 `null`('먹지 않음') |
  | 순서 | 기상에서부터 잰 시간으로 기상 ≤ 아침 < 점심 < 저녁 < 취침(먹지 않는 끼니는 건너뜀). 취침은 자정을 넘어도 되며(01:00), 다음 기상 전이어야 함 |
  | `use_calculated` | 직접 조정한 시각 대신 새 계산값을 쓸 `schedule_id` 목록(미리 보기에서 회원이 고른 회차). 빈 배열·생략 가능. 내 조정된 회차가 아니면 무시 |

  시각은 서버가 다시 계산하므로 보내지 않습니다. 회원이 고르는 것은 `use_calculated`뿐입니다.
- Response Body (200): `GET /users/me/daily-routines`와 같은 형식에 `changed_count`(시각·상태가 바뀐 회차 수)를 더합니다.
- 에러: `VALIDATION_ERROR`(422) → 칸 표시
  - 예: `{"routines.weekday.lunch_time": "점심은 아침보다 늦게 입력해 주세요"}`, `{"routines.weekday.sleep_time": "취침은 저녁보다 늦게 입력해 주세요"}`
  - 같은 시각: 새 일과로 한 약의 두 회차가 같은 '쓰는 시각'이 되면(복용 기록이 겹침) 일과 종류마다 봅니다. 칸은 뒤 회차가 기대는 일과 칸(끼니면 그 끼니 `routines.weekday.dinner_time`, 취침 전이면 `sleep_time`, 그 밖에는 `routines.weekday`)이고, 사유는 `"이 시각이면 {약 이름} 복용 시각이 겹쳐요"`입니다.
- 처리 순서(한 트랜잭션, 이 API가 커밋):
  1. 회원 행을 잠급니다(다른 시간표 함수와 같은 순서: 회원 → 약 → 기록).
  2. `daily_routines` upsert(`weekend: null`이면 그 행 삭제).
  3. 복용 중인 약(5-0 기준)마다 일과 종류별 `dose_schedules` 행을 다시 계산합니다. 주말 일과를 지웠으면 `weekend` 행을 지우고, 새로 생겼으면 평일 행의 `adjusted_time`·`adjust_warning`을 복사해 만듭니다(주말에도 쓰던 조정값 유지). 단 그 평일 행이 `use_calculated`에 있으면 복사하지 않습니다(#294 설아 리뷰).
  4. `adjusted_time`은 그대로 두되 `use_calculated`에 있으면 `adjusted_time`·`adjust_warning`을 지웁니다. 남긴 조정값은 그 일과 종류의 새 끼니 시각과 앞뒤 회차로 경고를 다시 판정합니다(`PATCH /dose-schedules` 규칙). 새 일과로 확인 필요(`needs_check`)가 된 회차는 경고를 비웁니다.
  5. 앞으로의 복용 기록: 지금 이후 `pending`만 지우고 새 시간표(4-10 '쓰는 시각')로 다시 만듭니다. 지울 기록의 '오늘'과 '지금 이후'는 **바꾸기 전 일과**로 계산한 복용 일시로 고르고, 새로 만드는 기록은 새 일과로 계산합니다(취침을 자정 넘게 바꿔도 이미 있는 칸과 겹치지 않게, #304 설아 리뷰 1·2). `taken`·`missed`와 지난 기록은 그대로입니다. 오늘 회차는 `recalculate_schedule()`과 같이 옛 시각이 아직 안 지났으면 오늘부터, 지났으면 내일부터입니다.
  6. 진료 준비 질문(약 단위):
     - 새로 `meal_skipped`가 된 약은 `add_auto_question(reason=routine_conflict)`. 그 약의 모든 회차에서 `meal_skipped`가 없어지면 `resolve_questions_for_item(reasons=[routine_conflict])`.
     - 4번에서 조정 경고가 새로 생긴 약(전에 경고가 없던 회차에 경고가 생김, 이미 경고가 있던 회차는 질문을 다시 만들지 않음)은 `add_auto_question(reason=time_adjusted, context_detail=조정 시각)`(`PATCH /dose-schedules`와 같음, #294 설아 리뷰). 그 약의 모든 회차에서 조정 경고가 없어지면 `resolve_questions_for_item(reasons=[time_adjusted])`(#294 재경 리뷰).
  7. 오늘 기록이 바뀌었으면 `judge_flower()`로 오늘 꽃을 다시 판정합니다. '오늘'은 바꾸기 전 일과의 `routine_day()`입니다.
- 비고:
  - 처방이 없으면 일과만 저장합니다.
  - 미리 보기와 저장 사이에 처방이 바뀌어도 저장 때 다시 계산하므로 결과는 저장 시점 기준입니다.

### [PATCH] /api/v1/dose-schedules/{schedule_id}
- 설명: 계산된 복용 시각을 회원이 직접 바꿉니다. 처방 조건을 벗어나면 경고를 돌려주지만 저장은 합니다(REQ-MED-010).
- 인증: 필요
- 관련 요구사항: REQ-MED-010, REQ-MED-015
- 관련 화면: A-2 홈(오늘의 복약 회차), C-2 약 상세 `[복용 시각 수정]`
- 관련 테이블: `dose_schedules`, `intake_logs`, `daily_flowers`, `visit_questions`
- Path / Query: Path `schedule_id`(`dose_schedules.id`, 회차 하나 × 일과 종류 하나)
- Request Body:

  ```json
  { "adjusted_time": "08:00" }
  ```
  `null`을 보내면 조정을 지우고 계산된 시각으로 돌아갑니다.
- Response Body (200):

  ```json
  {
    "schedule_id": 9001,
    "prescription_item_id": 502,
    "dose_no": 1,
    "day_type": "weekday",
    "applies_to": ["weekday", "weekend"],
    "adjusted_time": "08:00",
    "dose_time": "08:00",
    "warning": "after_meal_moved_before",
    "applies_from": "2026-12-17",
    "visit_question_added": true
  }
  ```
  - `applies_to`: 이 행이 쓰이는 날. 주말 일과가 없으면 평일 행이 주말에도 쓰여서 `["weekday", "weekend"]`, 주말 일과가 있으면 그 행만입니다. 화면은 주말 일과가 있을 때 "평일 시간만 바뀌어요"처럼 알려 줍니다.
  - `warning`: `null` / `after_meal_moved_before`(식후 약을 식사 전으로) / `before_meal_moved_after`(식전 약을 식사 시각이나 그 뒤로) / `order_changed`(같은 약 앞뒤 회차와 순서가 뒤바뀜). 문구는 프론트가 가집니다.
  - `applies_from`: 다시 만든 기록 중 새 시각이 처음 쓰이는 `log_date`입니다. 남은 복용 기록이 없으면 `null`입니다(마지막 날 옛 시각이 지난 뒤). 기록을 만들기 전에 따로 예측하지 않고 다시 만든 기록에서 읽어, 응답과 기록이 어긋나지 않습니다(#310 설아 리뷰 2). 이 행이 쓰이지 않는 날(주말 일과가 있을 때 평일 행의 토·일)은 건너뜁니다.
    - 보통은 옛 시각이 아직 안 지났으면 오늘, 지났으면 내일입니다(12/7 결정, 회원에게 묻지 않음). 오늘 그 회차의 `pending`이 지금 이후에 있으면 '안 지남'이고('오늘'은 `routine_today()`, '지금 이후'는 4-10 '하루'의 복용 일시라 01:00에 자는 회원이 23:00·00:30에 바꿔도 그날 01:00 칸은 안 지남), 이미 먹은 칸은 그대로 둡니다.
    - 새 시각이 오늘 남은 다른 칸(지난 `pending`·`taken`·`missed`)과 같으면 같은 시각 기록을 둘 만들 수 없어서, 그 회차의 오늘 칸은 옛 시각 그대로 두고 내일부터입니다(`recalculate_schedule()` 처리 순서 4와 같음, #310 설아 리뷰 1).
    - 시작 전 처방이면 첫 기록 날짜입니다.
  - `visit_question_added`: 경고가 있어 진료 준비 질문(`time_adjusted`)이 있으면 `true`(이미 있던 질문이면 그대로 둠).
- 에러: `NOT_FOUND`(404) 없는 시간표·다른 회원 / `VALIDATION_ERROR`(422) 시각 형식(생활 일과와 같이 `"HH:MM"`만, 초·시간대·한 자리 시도 `fields.adjusted_time` "시각은 07:00처럼 입력해 주세요", #310 재경 리뷰 3)·`adjusted_time` 칸 없음, 같은 약·같은 일과 종류의 다른 회차와 같은 시각(`fields.adjusted_time` "다른 회차와 같은 시각이에요", 복용 기록이 겹침), `needs_check` 회차(`fields.adjusted_time` "복용 조건을 먼저 골라 주세요"), 복용이 끝난 약(종료일 < `routine_today()`, `fields.adjusted_time` "복용이 끝난 약이에요")
- 비고:
  - 바꾸는 화면에 "복용 시간을 자주 바꾸기 전에 약사와 상의하세요"를 늘 보여 줍니다(12/7 약사 확인).
  - 경고 기준(12/15 설아 제안, 유정 동의): `interval_hours`(n시간 간격)가 아직 없어 '처방보다 간격이 짧음'은 판단하지 않습니다. 같은 약 회차끼리 시각이 같아지면 422, 순서가 뒤바뀌면 `order_changed` 경고입니다. 간격 조건이 생기면 그때 더합니다.
  - 경고 판정 세부(`adjust_warning()`, `PUT /users/me/daily-routines`도 같은 함수): 끼니 시각·앞뒤 회차와 모두 경계부터 잰 분으로 비교합니다(저녁 식후를 00:10으로 옮겨도 '식사 전'이 아님). 식후는 식사 시각보다 이르면, 식전은 식사 시각과 같거나 늦으면 경고입니다. 앞뒤 회차는 같은 일과 종류에서 시각이 있는 가장 가까운 회차입니다. 끼니 경고와 `order_changed`가 같이 해당하면 끼니 경고를 남기고, 먹지 않는 끼니는 끼니 경고를 보지 않습니다.
  - 경고가 있으면 `adjust_warning`에 남기고 `add_auto_question(reason=time_adjusted, context_detail="08:00")`을 부릅니다(약국). 조정을 지우거나 경고가 없어지면 그 약의 다른 회차에도 경고가 없을 때 `resolve_questions_for_item(reasons=[time_adjusted])`.
  - 놓친 회차 때문에 종료일을 늘리지 않습니다(12/7 결정).
  - `recalculate_schedule()`과 같이 회원 → 약 행을 잠근 뒤, 지금 이후 `pending`의 `scheduled_time`만 새 시각으로 다시 만듭니다. 같은 기록 함수(`rebuild_future_logs()`)를 쓰고 오늘(`routine_today()` 기준) 꽃을 다시 판정합니다. 조건·일과는 바뀌지 않아 `recalculate_schedule()` 자체는 부르지 않습니다(`routine_conflict` 질문은 그대로).

### 기존 API에 더하는 칸 (2차)

| API | 더하는 칸 | 담당 |
| --- | --- | --- |
| `GET /intakes?date=`(4장), `GET /home`(5장, 같은 함수) | 칸 안의 약마다 `schedule_id`, `is_adjusted`(12/15 설아: 회차 시각은 `intake_logs.scheduled_time` 그대로, `calculated_time`은 넣지 않음). `schedule_check_items[].conditions[].reason`에 `meal_skipped`(오늘 일과·시간표 행 기준, 약 `reason`은 `timing_unknown` → `meal_unknown` → `meal_skipped` 순. `conditions`는 `meal_unknown`·`meal_skipped` 약에 내려주고 회차마다 끼니 버튼·안내를 나눔). `uses_default_routine`은 실제 값. 날짜 기준은 `routine_today()`. 회차 `reason`은 지금 일과가 아니라 저장된 시간표 행으로 정함(끼니를 아는 식전·식후 회차의 행이 `needs_check`면 `meal_skipped`, 행이 없으면 `timing_unknown`, #304 설아 리뷰 5). 홈 칸 순서·`slot_status`·`next_dose`·30분 묶기도 시각 글자가 아니라 복용 일시(4-10 '하루')로 판단(#304 설아 리뷰 4) | 민정 · 설아(5장) |
| `GET /prescriptions/{prescription_id}`(5장) | 회차마다 `schedule_id`, `is_adjusted`. 처방 상세·약 상세·내 약 목록의 `dose_time`·`reason`은 오늘(`routine_today()`) 일과·시간표 행 기준이라 `meal_skipped`가 나옴. 가이드가 쓰는 `get_confirmed_prescription()`도 같은 기준(가이드 `how_to_take.dose_times`가 주말엔 주말 시각, 12/16 회의) | 설아(5장) |
| `create_prescription()`, `recalculate_schedule()`(4장 내부) | 회원 일과로 일과 종류별 행 계산, `scheduled_time` = 조정 시각 ?? 계산 시각, `log_date` 규칙(4-10). `create_prescription()`은 `meal_skipped`를 `conditions_to_confirm`에 넣지 않고(홈 `schedule_check_items`에만, 12/16 설아 디코 답) 그 회차만 기록을 빼며 `routine_conflict` 질문을 더함. 회원 일과로 같은 약 두 회차가 같은 시각이면 아무것도 저장하기 전에 422(같은 약·날·시각 기록은 하나뿐, 12/17 민정). 종료 판단·꽃 판정의 '오늘'은 `routine_today()` 기준, `first_intake_at`은 복용 일시(자정 넘은 회차는 다음 날짜, #304 설아 리뷰 3). `POST /prescriptions` 응답 `uses_default_routine`은 실제 값 | 민정 |

### 4-11. 처방 수정·삭제 (2차, REQ-MED-004)

C-1 처방 묶음 헤더의 `⋮` 메뉴(수정·삭제)가 부릅니다. 범위는 12/15 설아와 정했습니다.

- 고칠 수 있는 것: 처방 정보(병원명·처방일·메모)와 약마다 1회 용량 문구·복용 일수
- 고치지 않는 것: 하루 횟수, 약 추가·삭제. 화면은 "새 처방으로 등록해 주세요"로 안내합니다. 복용 조건은 6장 `PATCH /dose-conditions`, 복용 시각은 4-10 `PATCH /dose-schedules`로 고칩니다.

### [PATCH] /api/v1/prescriptions/{prescription_id}
- 설명: 처방 정보와 약마다 1회 용량 문구·복용 일수를 고칩니다. 보낸 칸만 바꾸는 부분 수정입니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-004
- 관련 화면: C-1 처방 묶음 헤더 `⋮` → 수정
- 관련 테이블: `prescriptions`, `prescription_items`, `intake_logs`, `daily_flowers`
- Path / Query: Path `prescription_id`(`prescriptions.id`)
- Request Body:

  ```json
  {
    "hospital_name": "다올내과의원",
    "prescribed_date": "2026-12-14",
    "memo": "혈압약 용량 바뀜",
    "items": [
      { "prescription_item_id": 502, "dose_per_time": { "text": "2정" }, "total_days": 28 }
    ]
  }
  ```

  | 칸 | 규칙 |
  | --- | --- |
  | `hospital_name` | 0~100자, `null`이면 지움. 앞뒤 공백을 지우고 빈 글자면 `null`(`POST /prescriptions`와 같음) |
  | `prescribed_date` | `YYYY-MM-DD` 또는 `null`. 바꿔도 약의 `start_date`는 그대로입니다(같이 바꾸면 기록이 전부 밀림) |
  | `memo` | 0~500자, `null`이면 지움. 앞뒤 공백·빈 글자는 `hospital_name`과 같음 |
  | `items[].prescription_item_id` | 이 처방의 약. 다른 처방·다른 회원의 약이면 404. 같은 약을 두 번 보내면 422 "같은 약이 두 번 있어요" |
  | `items[].dose_per_time.text` | 1~50자, 빈칸 불가(`POST /prescriptions`와 같음) |
  | `items[].total_days` | 1~365. 값이 바뀔 때만 검사: 바꾼 새 종료일(`start_date + total_days − 1`)이 오늘(`routine_today()`)보다 앞이 되면 422. 같은 값이면 검사하지 않음(끝난 처방의 용량 문구만 고칠 때, #294 설아 리뷰) |

- Response Body (200): `GET /prescriptions/{prescription_id}`(5장)와 같은 형식입니다.
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방·이 처방의 약이 아님 / `VALIDATION_ERROR`(422) 위 규칙 위반(`fields`는 `items[0].total_days`처럼 입력 경로, 새 종료일이 오늘보다 앞이면 늘린 경우도 "오늘 이전에 끝나게 바꿀 수 없어요"), 빈 Body·`items: []`만·모르는 칸만 보냄(`fields.body`), 약에 `prescription_item_id`만 보냄(`fields.items[0]`)
- 처리 순서(한 트랜잭션, 이 API가 커밋):
  1. 회원 행 → 약 행 순서로 잠급니다(`recalculate_schedule()`과 같음).
  2. 처방 정보를 바꿉니다.
  3. 1회 용량 문구: `prescription_items.dose_text`와 `parse_dose_text()`(6-4)로 다시 만든 `dose_amount`·`dose_unit`을 바꾸고, 지금 이후 `pending` 기록의 `dose_text`만 새 문구로 바꿉니다. 지난 기록·`taken`·`missed`는 스냅샷 그대로입니다.
  4. 복용 일수: 늘리면 늘어난 날의 기록을 만들고, 줄이면 새 종료일 뒤의 기록을 지웁니다. 둘 다 `recalculate_schedule()`과 같은 경계로 지금 이후 `pending`만 다룹니다(`rebuild_future_logs()`). 시각은 4-10 '쓰는 시각'입니다.
     - 끝난 약을 늘려 다시 복용 중이 되면 시간표 행부터 지금 일과로 다시 계산합니다(일과 저장은 복용 중인 약만 다시 계산해서 끝난 약에는 옛 시각이 남아 있음). 지금 일과로 두 회차가 같은 시각이면 422(`items[0].total_days`, 4장 `recalculate_schedule()`과 같은 문장).
     - 끝난 약을 늘려도 지난 날(끝난 날 ~ 어제)은 채우지 않고 지금부터 만듭니다.
     - 확인 필요 회차가 있는 약은 늘려도 기록을 만들지 않습니다(회원이 고르면 `recalculate_schedule()`이 만듦).
  5. 복용 일수가 바뀌면 `judge_flower()`로 오늘(`routine_today()`) 꽃을 다시 판정합니다. 지난 날 꽃은 그대로입니다. 1회 용량 문구만 바꾸면 기록 수가 그대로라 판정하지 않습니다.
- 비고:
  - 가이드(`guides.is_outdated`)는 건드리지 않습니다. 1회 용량·복용 일수는 7-1 `how_to_take`가 조회 때마다 지금 처방으로 만들어서 D-2에 바로 새 값이 보이고, 저장된 가이드 내용은 약 공공데이터 원문만 보고 만들어서 다시 만들어도 같습니다(다시 만들기 횟수만 줄어듦). 이 범위에서는 '처방이 변경되었어요. 가이드를 다시 만들까요?'(REQ-MED-004)를 띄우지 않습니다(4-9 35, #294 채민 리뷰).
  - 데모 회원도 고칠 수 있습니다(12/15 설아).
  - 복용이 끝난 처방도 고칠 수 있고, 복용 일수를 늘려 종료일이 오늘 이후가 되면 다시 '복용 중'이 됩니다.

### [DELETE] /api/v1/prescriptions/{prescription_id}
- 설명: 처방을 지웁니다. 그 처방의 약·복용 조건·시간표·복용 기록·가이드도 함께 지워집니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-004, REQ-MED-015
- 관련 화면: C-1 처방 묶음 헤더 `⋮` → 삭제 → 확인 팝업
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `intake_logs`, `guides`, `guide_attempts`, `feedbacks`, `visit_questions`, `daily_flowers`
- Path / Query: Path `prescription_id`(`prescriptions.id`)
- Request Body: 없음
- Response: 204 No Content
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방 / `DEMO_NOT_ALLOWED`(403) 데모 회원(12/15 설아, USER-014)
- 처리 순서(한 트랜잭션, 이 API가 커밋):
  1. 회원 행을 잠그고, 내 처방인지 봅니다.
  2. 진료 준비 질문: 처방을 지우기 **전에** `delete_unasked_auto_questions_for_prescription()`(7-E)를 부릅니다. 지운 뒤에는 `prescription_id`가 비어서 찾을 수 없습니다.
  3. 처방 행을 지웁니다. DB가 함께 지우는 것(CASCADE): `prescription_items` → `dose_conditions` → `dose_schedules`, `intake_logs`(지난 기록 포함), `guides` → `guide_attempts`·`feedbacks`.
  4. 남는 것: '물어봤어요'를 누른 자동 질문과 버튼·직접 작성 질문(처방·약 칸만 비워짐, SET NULL), `medical_documents`(이미 `confirmed`이고 원본 파일은 확정 때 지움), 이어서 먹는 약의 `continued_from_item_id`(비워짐).
  5. `judge_flower()`로 오늘(`routine_today()`) 꽃을 다시 판정합니다. 꽃이 피거나 지면 포인트도 같이 움직입니다(MED-022, 설아).
- 비고:
  - 확인 팝업 문구는 프론트가 가집니다(예: "처방을 지우면 이 처방의 복용 기록과 가이드도 함께 지워져요").
  - 지난 날 꽃(`daily_flowers`)과 받은 포인트는 그대로 둡니다. 지난 날의 done/total, 순응도·통계(7-A·7-D)는 기록이 지워진 만큼 바뀝니다(4-9 34).
  - 등록·삭제를 반복해도 포인트가 늘지 않게, 꽃이 필 때 +5·질 때 −5로 같이 움직입니다(12/15 설아).
  - 데모 회원의 403은 다른 검사보다 먼저 봅니다(없는 처방이어도 403).
  - 가이드를 만드는 중에 지우면: 작업이 아직 시작 전이면 가이드 행이 없어 건너뛰고(7-7 `run_guide_generation()`), 도중이면 시도 기록(`record_guide_attempt()`)과 상태 저장이 지워진 가이드를 찾지 못해 아무것도 남기지 않습니다. 이미 부른 LLM 호출은 `llm_call_logs`에 남습니다.

<!-- 민정 END -->

---

<!-- 설아 START · 홈·약 정보 -->
## 5. 홈·내 약·처방 조회

담당: 설아 · 관련 화면: A-2, C-1, C-2 · 관련 테이블: `intake_logs`, `daily_flowers`, `dose_schedules`, `dose_conditions`, `prescriptions`, `prescription_items`, `drugs`, `guides`(상태만 조회) · 내부 함수: `get_confirmed_prescription()`

> 1-4 양식으로 작성했습니다. 필드 이름과 enum 값은 1차 ERD(`daol_erd_phase1.dbml`)와 4장 응답 이름에 맞췄습니다.
> 와이어프레임 대조(11/20)대로 홈은 `/home/today` → `GET /home?date=`, 약 상세는 `/drugs/{drug_id}` → `GET /prescription-items/{prescription_item_id}`로 바꿨습니다. `timing_unknown` 약은 약 상세(C-2)에서 6장 `PATCH /dose-conditions`로 회차마다 고칩니다(4-9 24, 별도 수정 API는 1차에 두지 않음).
> `GET /users/me`, `GET·PUT /users/me/health-profile`은 구현만 설아가 맡고 명세는 4장 그대로 씁니다(11/23 공지).

5장을 쓰면서 다른 섹션에 함께 반영한 것(11/23, 각 담당자 확인 부탁드립니다):

| 섹션 | 바꾼 내용 | 담당 |
| --- | --- | --- |
| 4장 | `/home/today` 세 곳 → `/home?date=`, 4-9 23 `timing_unknown` 처리 경로(C-2 + `PATCH /dose-conditions`), 4-9 24 ✅(1차에 만들지 않음) | 민정 |
| 4장 | `create_prescription()` 1단계에 약 한 줄 검사 함수 `validate_drug_input(drug, *, index, manual)` 분리를 적음(`create_prescription()`이 직접 부름) | 민정 |
| 4장 | 문구 함수를 회차용 `format_condition_label()`과 약용 `format_condition_summary()`로 나눔. `/intakes`의 `as_needed_items`·`schedule_check_items` 칸 이름을 `condition_summary`로 바꿈. `get_daily_intakes()` 이름·위치와 커밋 규칙, `schedule_check_items` 규칙을 4장에 적음 | 민정 |
| 6장 | 약 상세 경로를 `GET /prescription-items/{prescription_item_id}`로 수정 | 채민 |
| 6장 | `PATCH /dose-conditions`: 관련 화면에 약 상세(C-2) 추가(C-1 진입 제거), `remaining_to_confirm`이 0이면 홈으로(C-2에서는 약 상세 새로고침), "식전·식후도 골라 주세요"는 약 상세(C-2)로 | 채민 |
| 6장 | `DELETE /scans/{scan_id}`(읽는 중 [취소], 11/20 합의) 추가, 3번 목록에 추가 | 채민 |
| 6장 | 6-1 `confirmed`와 확정 API 비고의 이동 화면 '처방 상세' → '홈'(REQ-OCR-004, 11/23 공지), 5장 `prescription_item_id` 질문 ✅ | 채민 |
| 6장 | 페이지 순서 바꾸기·'처방전이 아닌 것 같아요' 경고 질문에 답변 ✅ | 채민 |
| 7장 | 7-1 `how_to_take` 전체를 조회 때 `get_confirmed_prescription()` 값으로 채우도록 확장(복용 조건을 고쳐도 가이드와 처방이 어긋나지 않게) | 유정 |
| 7장 | 7-1 건강 프로필 문구, 7-7 1회 용량 `min`·`max` 질문 ✅ | 유정 |

### 5-0. 이 섹션의 공통 규칙

**표시용 값**: 화면이 계산하지 않고 서버가 만들어 내려줍니다. 4장 `GET /intakes`와 같은 규칙입니다.

| 값 | 규칙 |
| --- | --- |
| `drug_name` | `drug_id`가 있으면 `drugs.item_name`, 없으면 `prescription_items.drug_name_raw` |
| `ingredient_name` | `drugs.ingredient_name`. 매칭되지 않은 약은 `null`. 화면은 `상품명(성분명)`으로 붙여 보여 줍니다 |
| `has_public_data` | `drug_id`가 있으면 `true`. `false`이면 "이 약은 안내 정보가 없어요"(REQ-OCR-005) |
| `is_oral` | `drugs.is_oral`. `true`이면 먹는 약입니다. 매칭되지 않은 약과 제형을 모르는 약은 `null`입니다. 가이드 먹는 법 문장(7-1 `easy_text`)은 먹는 약이 분명할 때만 "드세요", 그 밖에는 "사용하세요"로 씁니다. 판단 기준은 `build_easy_text()`(`app/services/guide_text.py`)를 따릅니다(AGENTS.md 7장) |
| `dose_per_time` | `prescription_items.dose_text`를 `parse_dose_text()`(6-4)로 읽은 `{text, min, max, unit, parsed}` |
| `end_date` | `start_date + total_days − 1`(ERD에 칸 없음, 4장과 같음) |
| `remaining_days` | 오늘이 복용 기간 안이면 `end_date − 오늘 + 1`, 시작 전이면 `total_days`, 끝났으면 `0` |
| `condition_label` | `format_condition_label()`. 회차 하나의 문구: `아침 식후 30분`, `저녁 식전 30분`, `취침 전`, 확인 필요면 `복용 조건 확인 필요`(`timing_unknown`) 또는 `식후 30분 · 끼니 확인 필요`(`meal_unknown`). 식전·식후 0분이면 분을 빼고 `아침 식후`로 씁니다 |
| `condition_summary` | `format_condition_summary()`. 약 한 줄의 문구: `1일 3회 식후 30분`, `1일 2회 · 아침 식후 30분, 취침 전`, `필요시 (하루 최대 3회)`, `복용 조건 확인 필요`. 회차 조건이 모두 같으면 묶어서, 다르면 회차 문구를 이어서 씁니다. 식전·식후를 묶을 때 세 끼니를 다 먹는 게 아니면 끼니를 붙입니다: `1일 2회 아침·저녁 식후 30분`, `1일 1회 아침 식후 30분`(세 끼니 모두면 `1일 3회 식후 30분`) |
| `schedule_status` | 약 단위 `ok / needs_check / null(필요시)`(4-9 12) |
| `reason` | 회차: `condition_type`이 `NULL`이면 `timing_unknown`, 식전·식후인데 `meal`이 `NULL`이면 `meal_unknown`, 조건은 다 아는데 시간표가 `needs_check`이거나 시간표 행이 없으면 `timing_unknown`, 그 외 `null`(필요시 회차 포함). 판단은 `dose_reason()`·`dose_schedule_status()`(`app/services/prescription_query.py`) 한 곳에서 합니다. 약: 회차 하나라도 `timing_unknown`이면 `timing_unknown`, 아니면 `meal_unknown`, `ok`이면 `null`(4장 `GET /intakes`와 같음) |
| `drowsiness_label` | 졸음·어지러움 주의 배지 문구(이슈 #77, 11/27 회의 안건 7). `drugs.precautions` 원문에서 고른 근거 줄에 졸음이 있으면 `졸릴 수 있어요`, 어지러움·현기증이 있으면 `어지러울 수 있어요`, 둘 다 있으면 `졸리거나 어지러울 수 있어요`, 근거 줄이 없거나 매칭되지 않은 약은 `null`. 근거 줄은 증상 낱말과 '나타날·일어날·유발' 같은 말 또는 운전·기계 조작 주의가 함께 있는 줄이고, 허가정보의 이상반응·과량투여·소아 문단과 `○○계 :` 이상반응 목록 줄은 보지 않습니다. 판단은 `app/services/drowsiness_caution.py` 한 곳에서 합니다. 화면(C-1 약 카드, C-2)은 받은 문구를 그대로 배지로 보여 줍니다 |
| 복용 중 | 시작일과 상관없이 종료일이 오늘 이후인 약. 처방은 복용 중인 약이 하나라도 있으면 복용 중입니다(7-4 '복용 중인 약' 공용 함수와 같은 기준). 1차는 `prescriptions.status`를 바꾸는 작업이 없어서 목록은 날짜로 계산합니다 |

**에러 코드**: 이 섹션은 조회 API만 있어서 1-1 공통 코드(`NOT_FOUND`, `VALIDATION_ERROR` 등)만 씁니다.

### [GET] /api/v1/home?date=
- 설명: 홈(원형 약통) 화면에 필요한 값을 한 번에 돌려줍니다. 날짜를 바꾸면(요일 미니 약통) 같은 API를 그 날짜로 다시 부릅니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-005, REQ-MED-008, REQ-MED-009, REQ-MED-016, REQ-MED-017
- 관련 화면: A-2 홈(상단 요약, 요일 미니 약통, 원형 약통, 화분, 체크리스트, 필요할 때 복용, 기본 일과 배너, 가이드 안내, 빈 상태)
- 관련 테이블: `intake_logs`, `daily_flowers`, `prescription_items`, `dose_conditions`, `dose_schedules`, `drugs`, `prescriptions`, `guides`
- Path / Query: Query `date`(`YYYY-MM-DD`, 생략하면 오늘. 1차는 KST 날짜, 2차부터는 일과 기준 `routine_today()`, 4-10). 조회는 오늘−6일 ~ 오늘, 체크·취소는 오늘−3일 ~ 오늘(4장 `GET /intakes`와 같음)
- Request Body: 없음
- Response Body (200): 2026-11-20 18:00에 오늘을 조회한 예시입니다.

  ```json
  {
    "date": "2026-11-20",
    "is_today": true,
    "is_editable": true,
    "uses_default_routine": true,
    "has_active_prescription": true,
    "week": [
      { "date": "2026-11-15", "done_count": 0, "total_count": 0, "bloomed": false },
      { "date": "2026-11-16", "done_count": 0, "total_count": 0, "bloomed": false },
      { "date": "2026-11-17", "done_count": 3, "total_count": 3, "bloomed": true },
      { "date": "2026-11-18", "done_count": 2, "total_count": 3, "bloomed": false },
      { "date": "2026-11-19", "done_count": 4, "total_count": 4, "bloomed": true },
      { "date": "2026-11-20", "done_count": 2, "total_count": 4, "bloomed": false },
      { "date": "2026-11-21", "done_count": 0, "total_count": 4, "bloomed": false }
    ],
    "day_summary": { "log_date": "2026-11-20", "done_count": 2, "total_count": 4 },
    "flower": { "bloomed": false, "flower_code": null },
    "point_balance": 150,
    "next_dose": { "scheduled_time": "19:00", "slot_label": "저녁 식후" },
    "slots": [
      {
        "scheduled_time": "08:30",
        "slot_label": "아침 식후",
        "slot_status": "done",
        "items": [
          { "intake_id": 3019, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "아침 식후 30분", "status": "taken", "taken_at": "2026-11-20T08:41:05+09:00" }
        ]
      },
      {
        "scheduled_time": "13:00",
        "slot_label": "점심 식후",
        "slot_status": "done",
        "items": [
          { "intake_id": 3020, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "점심 식후 30분", "status": "taken", "taken_at": "2026-11-20T13:12:40+09:00" }
        ]
      },
      {
        "scheduled_time": "19:00",
        "slot_label": "저녁 식후",
        "slot_status": "due",
        "items": [
          { "intake_id": 3021, "prescription_id": 512, "prescription_item_id": 1301, "drug_name": "다올정 10mg", "dose_text": "1정", "condition_label": "저녁 식후 30분", "status": "pending", "taken_at": null }
        ]
      },
      {
        "scheduled_time": "23:00",
        "slot_label": "취침 전",
        "slot_status": "due",
        "items": [
          { "intake_id": 3022, "prescription_id": 512, "prescription_item_id": 1302, "drug_name": "새싹캡슐", "dose_text": "1캡슐", "condition_label": "취침 전", "status": "pending", "taken_at": null }
        ]
      }
    ],
    "as_needed_items": [
      { "prescription_item_id": 1303, "drug_name": "햇살정", "dose_text": "1정", "condition_summary": "필요시 (하루 최대 3회)" }
    ],
    "schedule_check_items": [
      {
        "prescription_id": 512,
        "prescription_item_id": 1304,
        "drug_name": "물방울정",
        "dose_text": "1정",
        "condition_summary": "1일 2회 식후 30분 · 끼니 확인 필요",
        "schedule_status": "needs_check",
        "reason": "meal_unknown",
        "conditions": [
          { "condition_id": 5014, "dose_no": 1, "reason": "meal_unknown", "timing": "after_meal", "offset_min": 30 },
          { "condition_id": 5015, "dose_no": 2, "reason": "meal_unknown", "timing": "after_meal", "offset_min": 30 }
        ]
      },
      {
        "prescription_id": 512,
        "prescription_item_id": 1305,
        "drug_name": "구름정",
        "dose_text": "1정",
        "condition_summary": "복용 조건 확인 필요",
        "schedule_status": "needs_check",
        "reason": "timing_unknown"
      }
    ],
    "generating_guides": [
      { "prescription_id": 512, "hospital_name": "다올내과의원" }
    ]
  }
  ```
- 에러: `VALIDATION_ERROR`(422) 날짜 형식 오류 또는 조회 범위 밖 → 날짜 이동 버튼 비활성화로 미리 막습니다
- 비고:
  - `as_needed_items`, `schedule_check_items`, `day_summary`, `flower`, `is_editable`, `uses_default_routine`은 4장 `GET /intakes?date=`와 칸 이름·값이 같습니다. `slots`는 칸 모양은 같지만 아래 '칸 묶기'대로 다시 묶습니다. 같은 서비스 함수 `get_daily_intakes()`(4장, 민정)를 불러 그대로 담고, 홈에만 필요한 값(`slot_label`, `slot_status`, `week`, `next_dose`, `has_active_prescription`, `generating_guides`)을 더합니다. 지난 날짜 `pending` → `missed` 갱신도 그 함수가 하므로, 조회 API지만 이 API가 커밋합니다(4-9 5).
  - 홈 화면은 이 API만 부릅니다. 칸을 체크하면 `PATCH /intakes/{intake_id}`(4장) 응답의 `day_summary`·`flower`로 화면을 바로 고치고, 끼니를 고르면(`PATCH /dose-conditions`, 6장) 이 API를 다시 부릅니다(4장 `GET /intakes` 비고와 같음).
  - `slot_status`: 원형 약통 칸 상태입니다.

    | 값 | 언제 | 화면 |
    | --- | --- | --- |
    | `done` | 칸 안의 기록이 모두 `taken` | 복용 완료(뚜껑 닫힘 + 체크) |
    | `due` | 아직 다 먹지 않았고 칸의 마지막 회차 시각 전 | 먹을 차례(뚜껑 열림) |
    | `late` | 아직 다 먹지 않았고, 오늘 칸의 마지막 회차 시각이 지났거나 지난 날짜 | 시간 지남(연한 경고색). 수정 가능 기간이면 체크할 수 있습니다 |

  - 칸 묶기(12/3 회의 결정, 설아): 4장 칸(같은 복용 시각)을 **같은 끼니 + 식전/식후**(취침 전은 하나)이고 칸의 첫 회차와 **30분 이내**인 것끼리 한 칸으로 묶습니다. 여러 병원 약을 먹는 고령 회원이 아침에 7:30·8:00·8:30을 따로 챙기지 않게 하려는 것입니다(REQ-MED-009 묶음 규칙 중 1차로 당긴 부분. 병용 주의 확인 뒤 묶기는 2차).
    - 식전 약과 식후 약은 30분 이내여도, 같은 시각이어도 묶지 않습니다. 30분을 넘으면(예: 식후 2시간) 따로 칸입니다. 조건을 모르는 회차는 묶지 않고 원래 시각 칸에 둡니다.
    - 보여 주는 칸만 묶습니다. 복용 기록(`intake_logs.scheduled_time`)과 약 줄의 `condition_label`('아침 식후 30분')은 그대로입니다.
    - `scheduled_time`은 칸에서 가장 이른 회차 시각입니다. 같은 시각에 식전 칸과 식후 칸이 함께 있을 수 있습니다.
    - 병용 주의(REQ-MED-007)로 띄워 먹어야 하는 조합은 2차라 아직 보지 않습니다.
  - `slot_label`: 칸의 끼니와 식전/식후로 `아침 식전 / 아침 식후 / 점심 식전 / … / 저녁 식후`, 취침 전이면 `취침 전`, 조건을 모르면 `null`(화면은 시각만 표시)입니다.
  - `next_dose`: 오늘(`is_today: true`)만 채웁니다. `slot_status`가 `due`인 첫 칸입니다. 없거나 지난 날짜면 `null`입니다. 화면은 지금 시각과 비교해 "저녁까지 1시간"처럼 보여 줍니다.
  - `week`: 선택한 날짜와 상관없이 항상 오늘이 든 주의 일요일 ~ 토요일 7일입니다(12/14 디스코드). 오늘 이후 날짜는 미리 만든 기록으로 `total_count`만 세고 `done_count: 0`·`bloomed: false`입니다(체크는 오늘−3일 ~ 오늘만 가능). 화면은 오늘 이후 칸을 흐리게, 누를 수 없게 보여 줍니다. 개수는 `day_summary`와 같은 규칙(필요시 약 제외)이고, `bloomed`는 `daily_flowers` 행이 있는지입니다. `total_count: 0`이면 빈 동그라미로 보여 줍니다. 날짜별 집계 한 번으로 조회합니다.
  - `schedule_check_items`는 오늘만 담고, 지난 날짜면 빈 배열입니다. 복용 중인 약만 담습니다. `timing_unknown` 카드의 [처방 상세에서 확인하기]는 그 약의 약 상세(C-2, `GET /prescription-items/{prescription_item_id}`)로 보내고, 거기서 회차마다 `PATCH /dose-conditions`(6장)로 고칩니다(4-9 23).
  - 오늘(`is_today: true`)을 볼 때 `has_active_prescription: false`이면 빈 상태("처방전을 찍어 약을 등록해 보세요" + [처방 등록하기])를 보여 줍니다. 복용 중인 처방은 있는데 그날 칸이 없으면(예: 시작 전) 빈 상태 대신 빈 약통을 보여 줍니다. 지난 날짜는 이 값과 상관없이 그날 약통을 보여 줍니다(처방이 끝난 뒤에도 오늘−3일까지 고칠 수 있게, REQ-MED-019). 빈 상태에서도 `week`에 `total_count`가 0보다 큰 날이 있으면 요일 줄을 같이 보여 줍니다.
  - `generating_guides`: 복약·생활습관 가이드 중 하나라도 `generating`·`verifying`인 처방입니다(7-1 상태 값). 있으면 맨 위에 "약통에 새 약이 들어갔어요 · 가이드를 만들고 있어요"를 띄우고, 누르면 D-2로 갑니다. 홈은 이 값 때문에 다시 부르지 않습니다(진행 상황은 D-2가 7-1로 확인). 7-1의 5분 규칙에 따라 오래된 `generating`은 이 목록에서 뺍니다.
  - 기본 일과 배너(`uses_default_routine: true`)는 1차에 항상 보입니다(REQ-USER-013은 2차).
  - (2차, MED-022·023) `point_balance`: 지금 포인트(홈 헤더 오른쪽 `포인트`, 7-H). `flower.flower_code`: 그날 핀 꽃 종류(`flower_types.code`), 안 피었거나 기본 꽃이면 `null` → 화면은 기본 꽃을 그립니다.
  - 홈 화면의 '오늘'은 서버 응답의 `is_today`·`date`로만 정합니다. 2차부터 하루는 일과 기준(4-10, `routine_today()`)이라 기기의 KST 날짜와 다를 수 있습니다(#294, 채민 리뷰). 화면을 켜 둔 동안 날짜가 바뀌었는지는 `date` 없이 이 API를 다시 불러 `date`로 비교합니다(5분마다, 화면으로 돌아올 때).
  - (2차) `slots[].items[]`에 `schedule_id`(그날 일과 종류의 `dose_schedules.id`, 직접 조정 `PATCH /dose-schedules/{schedule_id}`에 씀)와 `is_adjusted`(`adjusted_time`이 있으면 `true`)를 더합니다. 회차 시각은 `intake_logs.scheduled_time` 그대로이고 `calculated_time`은 넣지 않습니다(4-10 '기존 API에 더하는 칸', 12/15 설아).

### [GET] /api/v1/prescriptions
- 설명: 내 약 목록입니다. 처방 묶음마다 약 카드를 함께 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-002
- 관련 화면: C-1 내 약 목록(`복용 중` / `복용 종료` 탭, 처방 묶음 헤더, 약 카드)
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `drugs`, `guides`
- Path / Query: Query `tab`(`active` 복용 중 / `ended` 복용 종료, 기본 `active`), `page`, `size`(1번 공통 규칙)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "items": [
      {
        "prescription_id": 512,
        "source": "manual",
        "hospital_name": "다올내과의원",
        "prescribed_date": null,
        "created_at": "2026-11-20T18:00:00+09:00",
        "start_date": "2026-11-20",
        "end_date": "2026-12-19",
        "drug_count": 3,
        "needs_check_count": 0,
        "guide_status": "generating",
        "items": [
          { "prescription_item_id": 1301, "drug_id": 1024, "drug_name": "다올정 10mg", "ingredient_name": "다올성분", "has_public_data": true, "condition_summary": "1일 3회 식후 30분", "start_date": "2026-11-20", "remaining_days": 30, "is_as_needed": false, "schedule_status": "ok", "reason": null, "drowsiness_label": null, "missed_doses": 0 },
          { "prescription_item_id": 1302, "drug_id": 2048, "drug_name": "새싹캡슐", "ingredient_name": "새싹성분", "has_public_data": true, "condition_summary": "1일 1회 취침 전", "start_date": "2026-11-20", "remaining_days": 30, "is_as_needed": false, "schedule_status": "ok", "reason": null, "drowsiness_label": "졸릴 수 있어요" },
          { "prescription_item_id": 1303, "drug_id": null, "drug_name": "햇살시럽", "ingredient_name": null, "has_public_data": false, "condition_summary": "필요시 (하루 최대 3회)", "start_date": "2026-11-20", "remaining_days": 5, "is_as_needed": true, "schedule_status": null, "reason": null, "drowsiness_label": null }
        ]
      }
    ],
    "page": 1,
    "size": 20,
    "total": 1
  }
  ```
- 에러: `VALIDATION_ERROR`(422) `tab`·`page`·`size` 값 오류
- 비고:
  - 탭 기준은 5-0 '복용 중'입니다. `active`는 복용 중인 약이 하나라도 있는 처방, `ended`는 모든 약이 끝난 처방입니다. `active` 탭의 약 카드에는 끝난 약도 함께 보여 주고 `remaining_days: 0`으로 내려줍니다.
  - 정렬은 처방일(없으면 등록일 `created_at`) 최근 순입니다.
  - `start_date`·`end_date`는 처방 안 약들 중 가장 빠른 시작일·가장 늦은 종료일입니다.
  - 약 카드의 `start_date`는 그 약의 시작일입니다. 시작일이 오늘보다 뒤면 `remaining_days`가 총 일수라서, 화면은 "○일 남음" 대신 "○월 ○일부터"로 보여 줍니다(C-1·C-2 공통).
  - 헤더 표시: 처방일이 `null`이면 "○월 ○일 등록"으로 보여 줍니다(7-3과 같음). 병원명이 `null`이면 "병원 이름 없음"입니다.
  - `needs_check_count`는 `schedule_status = needs_check`인 약 수입니다. 0보다 크면 헤더에 "복용 조건 확인 필요"를 보여 줍니다.
  - (2차, REQ-MED-010) 약 카드의 `missed_doses`: 끝난 약(종료일 < `routine_today()`)에서 먹었다고 체크하지 않은 복용 기록(`pending`·`missed`) 수입니다. 안 끝난 약·필요시 약은 `0`입니다. 0보다 크면 "약이 n회분 남았어요" + "남은 약은 약사·의사와 상의하세요"를 보여 줍니다(12/7 결정, 종료일은 늘리지 않음). 처방 목록 한 번에 약마다 따로 세지 않고 한 번의 집계 쿼리로 셉니다(12/21 설아).
  - `guide_status`는 복약 가이드 상태(7-1 값)이고, 행이 없으면 `null`입니다. [가이드 보기]는 상태와 상관없이 D-2로 보냅니다.
  - 결과가 없으면 `items: []`이고, 화면은 active탭이면 "등록한 약이 없어요" + [처방 등록하기], ended 탭이면 "복용이 끝난 처방이 없어요"(버튼 없음)를 보여 줍니다.
  - 처방 수정·삭제(`⋮` 메뉴, REQ-MED-004)와 병용 주의 표시(REQ-MED-007)는 2차입니다.

### [GET] /api/v1/prescriptions/{prescription_id}
- 설명: 처방 상세입니다. 약마다 회차별 복용 조건과 기본 일과로 계산한 복용 시각을 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-002, REQ-MED-008, REQ-MED-009
- 관련 화면: C-1 처방 상세(처방 묶음 헤더를 펼쳤을 때)
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `drugs`, `guides`
- Path / Query: Path `prescription_id`(`prescriptions.id`)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "prescription_id": 512,
    "source": "ocr",
    "hospital_name": "다올내과의원",
    "prescribed_date": "2026-11-20",
    "memo": null,
    "created_at": "2026-11-20T18:00:00+09:00",
    "start_date": "2026-11-20",
    "end_date": "2026-11-24",
    "is_active": true,
    "uses_default_routine": true,
    "guide": { "medication_status": "completed", "lifestyle_status": "completed" },
    "items": [
      {
        "prescription_item_id": 1301,
        "drug_id": 1024,
        "drug_name": "다올정 10mg",
        "drug_name_raw": "다올정10mg",
        "ingredient_name": "다올성분",
        "has_public_data": true,
        "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true },
        "times_per_day": 3,
        "total_days": 5,
        "start_date": "2026-11-20",
        "end_date": "2026-11-24",
        "remaining_days": 5,
        "is_as_needed": false,
        "condition_summary": "1일 3회 식후 30분",
        "schedule_status": "ok",
        "reason": null,
        "drowsiness_label": null,
        "doses": [
          { "condition_id": 5001, "dose_no": 1, "timing": "after_meal", "meal": "breakfast", "offset_min": 30, "condition_label": "아침 식후 30분", "dose_time": "08:30", "schedule_status": "ok", "reason": null },
          { "condition_id": 5002, "dose_no": 2, "timing": "after_meal", "meal": "lunch", "offset_min": 30, "condition_label": "점심 식후 30분", "dose_time": "13:00", "schedule_status": "ok", "reason": null },
          { "condition_id": 5003, "dose_no": 3, "timing": "after_meal", "meal": "dinner", "offset_min": 30, "condition_label": "저녁 식후 30분", "dose_time": "19:00", "schedule_status": "ok", "reason": null }
        ]
      },
      {
        "prescription_item_id": 1305,
        "drug_id": 3071,
        "drug_name": "구름정",
        "drug_name_raw": "구름정",
        "ingredient_name": "구름성분",
        "has_public_data": true,
        "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true },
        "times_per_day": 2,
        "total_days": 5,
        "start_date": "2026-11-20",
        "end_date": "2026-11-24",
        "remaining_days": 5,
        "is_as_needed": false,
        "condition_summary": "복용 조건 확인 필요",
        "schedule_status": "needs_check",
        "reason": "timing_unknown",
        "drowsiness_label": null,
        "doses": [
          { "condition_id": 5016, "dose_no": 1, "timing": null, "meal": null, "offset_min": null, "condition_label": "복용 조건 확인 필요", "dose_time": null, "schedule_status": "needs_check", "reason": "timing_unknown" },
          { "condition_id": 5017, "dose_no": 2, "timing": null, "meal": null, "offset_min": null, "condition_label": "복용 조건 확인 필요", "dose_time": null, "schedule_status": "needs_check", "reason": "timing_unknown" }
        ]
      }
    ]
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방 → "처방을 찾을 수 없어요" 후 내 약 목록으로 이동
- 비고:
  - `get_confirmed_prescription()`과 같은 조회 함수로 읽습니다(아래 내부 함수). 화면과 가이드·검증이 같은 처방 데이터를 쓰게 하기 위함입니다.
  - `dose_time`은 `dose_schedules`를 읽기만 합니다. 1차는 `calculated_time`(`day_type = weekday` 한 행), 2차부터는 오늘(`routine_today()`) 일과 종류 행의 4-10 '쓰는 시각'(`adjusted_time ?? calculated_time`)이고, 주말 일과가 없으면 주말에도 `weekday` 행입니다(4-10 '시간표 행'). 홈(`intake_logs.scheduled_time`)과 같은 시각이 되게 하기 위함입니다(#296 채민 리뷰). `needs_check` 회차와 필요시 약은 `null`입니다. 필요시 약은 `doses: []`입니다.
  - (2차) `doses[]` 회차마다 `schedule_id`·`is_adjusted`를 더합니다(4-10 '기존 API에 더하는 칸'). `dose_time`을 읽은 행과 같은 행의 값입니다. 필요시 약은 `doses: []`라 해당 없습니다.
  - 약 순서는 `prescription_items.id` 순(처방전 줄 순서)입니다.
  - `schedule_status = needs_check`인 약은 "복용 조건 확인 필요"를 표시하고, 카드를 누르면 약 상세(C-2)에서 고칩니다.
  - `guide`의 두 값은 7-1 상태 값이고, 행이 없으면 `null`입니다. 가이드 본문은 [가이드 보기] → 7-1로 받습니다.
  - `is_active`는 5-0 '복용 중' 기준입니다.

### [GET] /api/v1/prescription-items/{prescription_item_id}
- 설명: 약 상세입니다. 내 복용 정보(회차별 조건·복용 시각·남은 일수)와 공공데이터 약 정보를 함께 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-002, REQ-OCR-005
- 관련 화면: C-2 약 상세 정보, A-2 홈의 `timing_unknown` 카드에서 진입(복용 조건 고르기는 6장 `PATCH /dose-conditions`)
- 관련 테이블: `prescription_items`, `prescriptions`, `dose_conditions`, `dose_schedules`, `drugs`
- Path / Query: Path `prescription_item_id`(`prescription_items.id`)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "prescription_item_id": 1301,
    "prescription": { "prescription_id": 512, "hospital_name": "다올내과의원", "prescribed_date": "2026-11-20", "created_at": "2026-11-20T18:00:00+09:00" },
    "drug_id": 1024,
    "drug_name": "다올정 10mg",
    "drug_name_raw": "다올정10mg",
    "ingredient_name": "다올성분",
    "company": "다올제약",
    "image_url": "https://.../daol10.jpg",
    "has_public_data": true,
    "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true },
    "times_per_day": 3,
    "total_days": 5,
    "start_date": "2026-11-20",
    "end_date": "2026-11-24",
    "remaining_days": 5,
    "is_as_needed": false,
    "condition_summary": "1일 3회 식후 30분",
    "schedule_status": "ok",
    "reason": null,
    "drowsiness_label": "졸리거나 어지러울 수 있어요",
    "doses": [
      { "condition_id": 5001, "dose_no": 1, "timing": "after_meal", "meal": "breakfast", "offset_min": 30, "condition_label": "아침 식후 30분", "dose_time": "08:30", "schedule_status": "ok", "reason": null, "schedule_id": 9001, "is_adjusted": false,
        "schedules": [{ "schedule_id": 9001, "day_type": "weekday", "dose_time": "08:30", "is_adjusted": false }] },
      { "condition_id": 5002, "dose_no": 2, "timing": "after_meal", "meal": "lunch", "offset_min": 30, "condition_label": "점심 식후 30분", "dose_time": "13:00", "schedule_status": "ok", "reason": null },
      { "condition_id": 5003, "dose_no": 3, "timing": "after_meal", "meal": "dinner", "offset_min": 30, "condition_label": "저녁 식후 30분", "dose_time": "19:00", "schedule_status": "ok", "reason": null }
    ],
    "missed_doses": 0,
    "drowsiness_lines": ["(18) 졸음, 어지러움 또는 시각장애를 경험한 환자는 운전이나 기계를 다루는 일을 피한다."],
    "drug_info": {
      "efficacy": "…",
      "usage_text": "…",
      "precautions": "…",
      "side_effects": "…",
      "storage_method": "…",
      "source_name": "식품의약품안전처 의약품개요정보(e약은요)",
      "data_fetched_at": "2026-11-01"
    }
  }
  ```
  공공데이터에 없는 약(`drug_id: null`)은 `has_public_data: false`이고 `ingredient_name`·`company`·`image_url`·`drug_info`가 `null`, `drowsiness_label`이 `null`, `drowsiness_lines`가 `[]`입니다.
- 에러: `NOT_FOUND`(404) 없는 약·다른 회원의 약 → "약 정보를 찾을 수 없어요" 후 내 약 목록으로 이동
- 비고:
  - 처방 상세와 같은 조회 함수로 읽고, 약 한 줄만 골라 `drugs` 칸을 더합니다.
  - `drug_info` 칸은 `drugs` 컬럼 이름을 그대로 씁니다. 비어 있는 칸은 `null`이고, 화면은 그 섹션을 숨깁니다. 허가정보(`permit`) 약은 `drugs.side_effects`가 비어 있고 부작용이 `precautions` 안 '이상반응' 문단에 있어서, 복약 가이드(`build_drug_sources()`)와 같은 문단 규칙으로 '이상반응·부작용' 문단을 `side_effects`로 옮기고 `precautions`에서는 뺍니다(`split_side_effects()`, `app/services/medication_guide.py`). 과량투여·보관 같은 나머지 문단은 `precautions`에 그대로 두고, 화면에 전부 보여 주므로 가이드용 3,000자 제한은 적용하지 않습니다. 이상반응 문단이 없으면 `side_effects: null`입니다(12/3 회의 안건 6). e약은요 약은 두 칸을 그대로 씁니다. 하단에 `출처: {source_name} · {data_fetched_at} 기준`을 표시합니다(REQ-MED-002). `source_name`은 약마다 달라질 수 있어서 `drugs.data_source`로 정합니다: `easy_drug` → "식품의약품안전처 의약품개요정보(e약은요)", `permit` → "식품의약품안전처 의약품 허가정보"(e약은요에 없는 처방약을 허가정보로 보충). 기준일은 `drugs.data_fetched_at`(우리가 받아 온 날)이고, `drugs.source_updated_at`(식약처 수정일)은 화면에 쓰지 않습니다(11/23 유정·민정).
  - `drug_info: null`이면 "이 약은 안내 정보가 없어요" + 내 복용 정보 카드만 보여 줍니다.
  - `schedule_status = needs_check`이면 내 복용 정보 카드에서 `reason`이 있는 회차마다 고르기 칩을 보여 주고, 그 회차의 `condition_id`로 6장 `PATCH /dose-conditions/{condition_id}`를 부릅니다. `timing_unknown` 회차는 식전·식후·취침 전과 끼니·분을, `meal_unknown` 회차는 끼니만 고릅니다(B-2 이어서 고르기와 같은 칩). 저장할 때마다 이 API를 다시 불러 화면을 갱신합니다.
  - 하루 횟수·필요시 여부·용량·일수는 B-2에서 저장 전에 확인한 값이라 1차에서는 고치지 않습니다. 확인이 끝난 약의 복용 시각·복용법 수정(REQ-MED-010, REQ-MED-004)은 2차입니다.
  - `drowsiness_lines`는 `drowsiness_label`(5-0)의 근거 줄을 주의사항 원문 그대로, 원문 순서대로 담습니다. 배지가 없으면 `[]`입니다. 화면은 배지 아래에 "약 주의사항에 이런 내용이 있어요"와 이 줄들을 보여 줍니다. 문구를 새로 만들지 않고 원문만 보여 줍니다(AGENTS.md 7장). 허가정보의 이상반응 문단에서는 고르지 않아서 근거 줄은 항상 `drug_info.precautions` 안에 있습니다(이슈 #77)
  - `image_url`은 공공데이터의 낱알 이미지 주소이며, 없으면 `null`이고 화면은 기본 약 그림을 씁니다.
  - (2차, REQ-MED-010) `doses[].schedule_id`·`is_adjusted`: `dose_time`과 같은 행(오늘 일과 종류의 시간표 행, 없으면 평일 행)의 `dose_schedules.id`와 `adjusted_time`이 있는지입니다. 행이 없으면 `null`·`false`입니다. `[복용 시각 수정]`은 이 `schedule_id`로 4-10 `PATCH /dose-schedules/{schedule_id}`를 부르고, 저장 뒤 이 API를 다시 부릅니다. `missed_doses`는 `GET /prescriptions` 약 카드와 같고, 같은 함수로 만드는 처방 상세(`GET /prescriptions/{prescription_id}`)의 약 한 줄에도 같은 칸이 있습니다(12/21 설아).
  - (2차, REQ-MED-010) `doses[].schedules`: 그 회차의 시간표 행 전부(`weekday` → `weekend` 순)입니다. 칸마다 `schedule_id`, `day_type`, `dose_time`(`adjusted_time ?? calculated_time`, 확인 필요 행은 `null`), `is_adjusted`입니다. 주말 일과가 있는 회원은 `weekend` 행이 있어서, 평일에 열어도 주말 시각을 고칠 수 있게 C-2 시각 수정 칸이 행마다 하나씩 보입니다. 주말 일과가 없으면 `weekday` 행 하나입니다(`PUT /users/me/daily-routines`가 주말 일과를 지우면 `weekend` 행도 지움, 4-10). `schedule_id`·`dose_time`(오늘 쓰는 행)은 그대로 둡니다(#341 리뷰 질문 1, 12/21 설아).

### [내부] get_confirmed_prescription()
- 설명: 확정된 처방 하나를 회차별 복용 조건·복용 시각까지 담아 돌려줍니다. 가이드 생성(7-7)·가이드 검증(`verify_guide()`, 6장)·가이드 조회(7-1)가 같은 값을 쓰게 하는 공용 함수입니다.
- 관련 요구사항: REQ-OCR-004, REQ-MED-008, REQ-GUIDE-001, REQ-VERI-001
- 부르는 곳: 7-7 `run_guide_generation()`(유정), 7-1 조회(`how_to_take` 채우기), 6장 `verify_guide()`의 `prescription` 입력(채민)
- 관련 테이블: `prescriptions`, `prescription_items`, `dose_conditions`, `dose_schedules`, `drugs`
- 위치: `app/services/prescription_query.py` (반환 타입은 `app/dtos/prescription.py`의 `ConfirmedPrescription`)
- 시그니처 (Tortoise라 DB 세션을 넘기지 않습니다):

  ```python
  async def get_confirmed_prescription(
      prescription_id: int,
      *,
      user_id: int | None = None,   # 넘기면 소유 확인. 백그라운드 작업은 None
  ) -> ConfirmedPrescription: ...
  ```
- 반환: `GET /prescriptions/{prescription_id}` 응답에서 화면 전용 칸(`memo`, `guide`, `created_at`, `uses_default_routine`, `is_active`)을 뺀 값입니다. AI 파트 기획 문서 4-3 확정본·4-9 형식이며 칸 이름은 6·7장과 같습니다.

  ```python
  {
      "prescription_id": 512,
      "user_id": 17,
      "hospital_name": "다올내과의원",
      "prescribed_date": "2026-11-20",      # date → ISO 문자열
      "drugs": [
          {
              "prescription_item_id": 1301,
              "drug_id": 1024,               # 없으면 None
              "drug_name": "다올정 10mg",     # 5-0 표시 규칙
              "drug_name_raw": "다올정10mg",   # 처방전에 적힌 이름 그대로(항상 채움). 검증의 허용 이름
              "ingredient_name": "다올성분",
              "has_public_data": True,
              "is_oral": True,               # 먹는 약이면 True. 매칭 안 된 약·제형을 모르는 약은 None
              "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
              "times_per_day": 3,            # 필요시 약은 하루 최대 횟수 또는 None
              "total_days": 5,
              "start_date": "2026-11-20",
              "end_date": "2026-11-24",
              "is_as_needed": False,
              "schedule_status": "ok",       # ok / needs_check / None(필요시)
              "condition_summary": "1일 3회 식후 30분",
              "doses": [
                  {"condition_id": 5001, "dose_no": 1, "timing": "after_meal", "meal": "breakfast",
                   "offset_min": 30, "dose_time": "08:30", "schedule_status": "ok", "reason": None},
              ],
          },
      ],
  }
  ```
- 에러: 처방이 없거나 `user_id`가 다르면 `PrescriptionNotFoundError`를 던집니다. API에서는 `NOT_FOUND`(404)로 바꾸고, 7-7에서는 그 가이드를 `failed`로 처리합니다.
- 비고:
  - 7-1은 가이드를 조회할 때마다 이 함수로 `how_to_take`를 채웁니다.
  - 처방 상세 API와 같은 조회 함수 하나(`load_prescription(prescription_id)`)를 쓰고, 반환 모양만 다르게 만듭니다. 한 번의 조회로 약·회차·시간표·`drugs`를 함께 읽습니다(N+1 방지).
  - `dose_per_time`의 `min`·`max`·`parsed`는 ERD에 칸이 없어 `dose_text`를 `parse_dose_text()`(6-4, 채민)로 읽어 만듭니다(7-7 비고·6장 답변). 같은 글자면 항상 같은 결과입니다.
  - `dose_time`은 `dose_schedules`를 읽기만 합니다(계산은 4장 `calculate_schedule()`). 고르는 행과 값은 처방 상세와 같습니다(2차: 오늘 일과 종류 행의 `adjusted_time ?? calculated_time`). 7-1 `how_to_take.dose_times`도 이 값을 써서 홈·처방 상세·가이드의 시각이 같습니다.
  - 값은 JSON으로 바로 넣을 수 있도록 날짜를 문자열로, `Decimal`을 숫자로 바꿔 돌려줍니다(가이드 프롬프트·검증 입력용).
  - DB를 바꾸지 않고 커밋하지 않습니다.
  - `condition_summary` 문구에서 5-0에 없던 경우: 같은 조건인데 끼니가 하나라도 비어 있으면 `1일 2회 식후 30분 · 끼니 확인 필요`, `interval_hours` 조건인데 시간이 없으면 `복용 조건 확인 필요`, "1일 N회"의 N은 저장된 회차 수입니다.
  - 시간표(`dose_schedules`) 행이 없는 회차는 `schedule_status: needs_check`, `dose_time: null`로 돌려줍니다.

<!-- 설아 END -->

---

<!-- 설아 START · 처방 등록·검증 -->
## 6. 처방 등록·검증 (AI A)

담당: 설아 · 관련 화면: B-1, B-2, A-2(홈 끼니 고르기) · 관련 테이블: `medical_documents`, `document_pages`, `drugs`, `prescriptions`·`prescription_items`·`dose_conditions`(확정 시 생성), `dose_schedules`·`intake_logs`(복용 조건 수정 시 다시 계산) · 내부 함수: `verify_guide()`, `parse_dose_text()`, `mask_text()`, `check_full()`(6-4)

> AI 파트 기획 문서 v5의 6-1(AI A), 4-3, 4-10, 11-2를 1-4 양식으로 옮겨 적습니다.

> 퇴원요약지(OCR-006·007)는 범위에서 빠졌으므로 문서 종류는 `prescription`(처방전) / `pill_envelope`(약봉투) 두 가지만 받습니다. AI 문서 4-3의 `diagnoses[]`·`discharge_notes[]`·`excluded_drugs[]`와 페이지 순서 바꾸기는 넣지 않았습니다.
> AI 문서 4-3에서 바꾼 점: `scan_id`는 숫자(`medical_documents.id`), 약품 매칭은 `drug_code` 대신 `drug_id`(`drugs.id`)를 씁니다(1번 공통 규칙). 감량 단계(`taper_steps`)·간격(`interval_hours`)·약 형태(`form`)는 1차 직접 입력 범위에 맞춰 뺐습니다.

| 확인할 것 | 같이 볼 사람 |
| --- | --- |
| ✅ 확정 API는 채민님이 맡고, 저장은 민정님의 `create_prescription()`을 부릅니다(AI 문서 D11, 11/20). 채민님은 인식 결과를 이 함수의 입력 형식으로 넘기고 원본을 삭제합니다 | 민정 · 유정 |
| ✅ `create_prescription()` 입력 형식은 `POST /scans/{scan_id}/confirm` Request Body와 같은 모양입니다. 직접 입력도 같은 모양이고 `source`만 다릅니다(4장 4-9 #8) | 민정 |
| ✅ 약 검색은 `GET /drugs?q=&limit=` 하나로 처리합니다. 자동완성이라 `{"items": [...]}`만 돌려주는 예외를 1번 '목록' 규칙에 적었습니다(4장 4-9 #20). 응답 칸 이름은 ERD `drugs` 컬럼(`item_name`, `ingredient_name`, `company`)에 맞췄습니다 | 민정 · 설아 |
| ✅ 진행 상태 값: 1-2 규칙대로 ERD `document_status`(`uploaded / ocr_done / ocr_failed / confirmed / expired`)를 그대로 쓰고, 로딩 문구용으로 `step`(`reading / structuring`)을 따로 둡니다(6-1, 4장 4-9 #21) | 민정 · 설아 |
| 칸별 신뢰도 `{value, confidence, needs_check}`로 확인 화면의 노란색 강조를 표시합니다(6-2) | 설아 |
| 원본 이미지 API는 인증 헤더가 필요해서 `<img src>`로 바로 쓸 수 없습니다. `fetch`로 받아 blob URL로 띄워 주세요 | 설아 |
| ✅ 업로드는 한 번에 10장, OCR 호출은 회원당 하루 20회입니다(4장 4-9 #19, CLOVA OCR의 PDF 1회 10페이지와도 맞음) | 민정 |
| ✅ 복용 기록은 확정 시각 이후 회차부터 만듭니다. 복용 시작일이 과거여도 지난 회차는 만들지 않고, 종료일(시작일 + 총 일수)은 그대로 둡니다(4장 4-9 #7) | 민정 |
| ✅ `dose_conditions` 한 행 = 약 한 줄의 회차 하나이고, ID 이름은 `condition_id`입니다. 조건을 바꾼 뒤 재계산은 4장 `recalculate_schedule(conn, prescription_item_id)`를 부릅니다(4장 4-9 #9·#11) | 민정 |
| 1차 시간표가 계산하지 않는 조건(식간·공복·n시간 간격, 매일이 아닌 주기)은 인식은 하되 `needs_confirm: true`로 보내고, 확정 때는 1차 허용 값만 받습니다(6-2) | 민정 · 설아 |
| 공공데이터에 없는 약(`drug_id: null`)도 이름 그대로 저장할 수 있게 했습니다. 이 약의 가이드는 "이 약은 안내 정보가 없어요"로 나갑니다 | 민정 · 유정 |
| ✅ `verify_guide()`를 7장에 맞췄습니다(11/20 유정님과 합의): 칸 이름 `prescription_item_id`·`guide_id`, `kind="lifestyle"`이면 금지 표현만 검사, `user_conditions` 입력, `fallback_drug_ids` 없음(약 단위 실패는 코드 오류 → `failed`), 문장 바꾸기는 7-1 비고 표를 따름 | 유정 |
| 1차는 다시 쓰기가 없어 `verify_guide()`에 `attempt_no`·`is_last_attempt`를 두지 않았습니다. 7-7 검증 호출에서 두 인자를 빼 주세요 | 유정 |
| ✅ 가이드 `dose_times`는 조회 때 시간표 값으로 채웁니다(7-1 반영, 11/20). 그래서 복용 조건을 바꿔도 가이드와 어긋나지 않고, `verify_guide()`도 `dose_times`를 검사하지 않습니다 | 유정 |
| 7-7 질문에 대한 답: 1회 용량 `min`·`max`·`parsed`는 공용 함수 `parse_dose_text()`(6-4)로 만듭니다. 확정 API·`PATCH /scans`·`get_confirmed_prescription()`이 같은 함수를 써서 결과가 어긋나지 않게 합니다 | 설아 · 유정 |
| ✅ 5장 `get_confirmed_prescription()` 반환 형식의 `prescription_drug_id`를 6·7장과 같은 `prescription_item_id`로 맞췄습니다(11/23 5장 작성) | 설아 |
| ✅ 끼니 기본값은 4장 순수 함수 `fill_default_meals(doses, times_per_day)`(민정, DB 안 씀)로 채웁니다. `create_prescription()`이 저장 전에 부르고, `GET /scans/{scan_id}`도 같은 함수로 미리 채워 보여 줍니다(민정님 답변) | 민정 · 재경 |
| ✅ 홈의 끼니 고르기도 `PATCH /dose-conditions/{condition_id}`를 씁니다. 끼니만 보내도 되도록 부분 수정으로 바꿨습니다. 홈의 `schedule_check_items`에 `conditions: [{condition_id, dose_no, reason}]`을 넣기로 했습니다(4장 설아님 리뷰). `reason`은 확정 응답·`ConditionToConfirm`과 같은 값입니다 | 설아 · 민정 |
| ✅ ERD v2(`daol_erd.dbml`)에 맞췄습니다: `parsed_by`는 `rule` / `user`(LLM 복용법 해석은 ERD대로 2차), 문서 종류 `pill_envelope`, 확정 Body `drug_name`은 처방전에 적힌 이름(`drug_name_raw`), 원문 줄 `raw_text`(`source_text`), `is_oral`('먹는 약 아님'), `times_per_day` 1~4·`total_days` 1~365, 프롬프트 버전 `parse_document_v1`(`prompt_kind`) | 민정 · 유정 |
| 1차는 사전에 없는 복용법 문장을 LLM으로 해석하지 않고 바로 '복용 조건 확인 필요'로 둡니다(ERD `parsed_by.llm` [2차]). AI 기획 문서의 1차 복용법 해석(LLM) 범위도 2차로 옮겨야 합니다 → 유정님과 AI 문서 반영 | 유정 · 민정 |
| ✅ ERD 칸 이름에 맞춰 `document_type` → `doc_type`, `expires_at` → `image_delete_due_at`으로 바꿨습니다(1번 공통 규칙, 민정님 답변). `prescribed_date`는 `prescriptions.prescribed_date`로 저장되므로 그대로 둡니다 | 민정 |
| ✅ 같은 파일 다시 올리기 감지("이미 올린 사진이에요", `file_hash`)와 여러 장의 병원명·처방일이 다를 때 "다른 처방전이 섞여 있는 것 같아요" 안내는 2차입니다(11/23 설아, REQ-OCR-001). 1차는 `file_hash` 값만 저장합니다. 2차에 넣을 때는 `POST /scans`에서 막지 않고 응답에 `duplicate_pages: [1]`로 알려 주는 안을 씁니다 | 설아 · 민정 |
| ✅ 페이지 순서는 업로드 화면(B-1-1)의 ↑↓로 정하고 올린 순서가 `page_no`가 되므로 확인 화면에서는 바꾸지 않습니다. '처방전이 아닌 것 같아요'는 따로 경고하지 않고 `no_drug_found` 실패 화면의 문서 종류 다시 고르기로 대신합니다(11/23 설아, 와이어프레임 B-1) | 설아 |


### 6-1. 진행 상태 (`document_status` + `step`)

| `status` | `step` | 화면 | 다음 행동 |
| --- | --- | --- | --- |
| `uploaded` | `reading` | "처방전을 읽고 있어요" | 2초마다 다시 조회 |
| `uploaded` | `structuring` | "약 정보를 정리하고 있어요" | 2초마다 다시 조회 |
| `ocr_done` | `null` | 인식 결과 확인 화면(B-2) | 회원이 확인·수정 후 확정 |
| `ocr_failed` | `null` | `message` + [다시 찍기] / [직접 입력하기] | B-1으로 돌아가거나 직접 입력(`POST /prescriptions`) |
| `confirmed` | `null` | 홈으로 이동 | `prescription_id` 사용 |
| `expired` | `null` | "파일이 삭제됐어요. 다시 올려 주세요" | B-1 |

- `ocr_done`은 OCR과 약 정보 정리가 **모두** 끝난 상태입니다(이름은 ERD를 따름).
- `step`은 `medical_documents.step`에 저장합니다(`uploaded`일 때만 값, 그 밖에는 `NULL`). 마이그레이션 `2_..._scan_step_masked_lines`로 추가했습니다(#63).
- 읽은 OCR 줄은 `mask_lines()`로 가린 뒤 암호화해 `medical_documents.masked_lines`에 둡니다. 문서 종류를 다시 고를 때(`PATCH /scans` ②) OCR을 다시 부르지 않고 이 줄로 정리만 다시 합니다. `document_pages.ocr_text`에는 줄 번호·글자별 신뢰도가 없어서 따로 둡니다. 확정(`confirmed`)·만료(`expired`) 때 `parsed_result`와 함께 `NULL`로 비웁니다(REQ-NFR-004, #63).
- 최대 대기 시간: 업로드 후 **90초**(제안, 가상 처방전 테스트 후 조정). 90초가 지나도 끝나지 않으면 서버가 `ocr_failed`(`fail_reason: timeout`)로 바꾸고, 프론트도 90초가 지나면 조회를 멈추고 실패 화면을 보여 줍니다.

실패 사유(`fail_reason`)와 화면 문구(`message`)는 아래와 같습니다. `message`는 서버가 내려 주므로 그대로 띄우면 됩니다.

| `fail_reason` | 언제 | `message` |
| --- | --- | --- |
| `ocr_error` | CLOVA OCR 오류·10초 초과가 재시도 2회 후에도 계속됨. PDF 페이지를 그리지 못함(검사는 통과했지만 그리다 깨진 PDF, 다시 시도하지 않음) | "인식에 실패했어요. 잠시 후 다시 올리거나 직접 입력해 주세요" |
| `no_text` | 글자를 거의 읽지 못함(흐림·빛 반사·잘림) | "글자를 읽지 못했어요. 밝은 곳에서 문서 전체가 나오게 다시 찍어 주세요" |
| `no_drug_found` | 글자는 읽었지만 약 줄을 찾지 못함. LLM이 찾은 약이 모두 OCR 줄에 없어서 빠진 경우도 포함(`POST /scans` 비고) | "약 정보를 찾지 못했어요. 문서 종류를 다시 고르거나 직접 입력해 주세요" |
| `structure_error` | 약 정보 정리가 1회 재요청 후에도 실패 | "약 정보를 정리하지 못했어요. 직접 입력해 주세요" |
| `timeout` | 90초 안에 끝나지 않음 | "인식에 실패했어요. 잠시 후 다시 올리거나 직접 입력해 주세요" |

### 6-2. 인식 결과에서 쓰는 모양

**칸 객체**: OCR에서 읽은 칸은 `{value, confidence, needs_check}`로 내려줍니다. `needs_check`가 `true`인 칸만 노란색 + "확인이 필요해요"로 표시합니다.

| 칸 | `confidence` | `needs_check`가 `true`인 경우 |
| --- | --- | --- |
| OCR 글자에서 바로 온 칸(약품명, 숫자) | 그 칸을 이루는 OCR 단어 신뢰도 중 가장 낮은 값 | 0.8 미만(출발점, 테스트 후 조정) |
| 정리하면서 원문과 다른 형태로 바뀐 칸 | `null` | 항상 |
| 회원이 고친 칸 | `null` | 항상 `false`. 단, 고친 용량을 읽을 수 없거나(`parsed: false`) 정·캡슐·포 0.25 미만·4 초과면 `true` |

**용량**(`dose_per_time`): AI 문서 4-9 모양 `{text, min, max, unit, parsed}`에 `confidence`, `needs_check`를 더합니다. `parsed: false`(적당량 등)면 `needs_check: true`이고 "용량을 확인해 주세요"를 띄웁니다. 정·캡슐·포인데 `min`이 0.25 미만(예: `0.1정`)이거나 `max`가 4 초과(예: `10정`)여도 OCR이 숫자를 잘못 읽었거나 처방에서 잘못 적었을 수 있어 `needs_check: true`입니다(OCR 용량·고친 용량 모두, 확정은 막지 않음. 4 초과는 12/3 #159 리뷰 결정). 읽을 수 없는 용량(`적당량` 등)도 그대로 확정할 수 있지만, 빈칸(`text: ""`)으로는 확정할 수 없습니다(4장 확정 검사, 프론트는 "용량을 입력해 주세요" 표시). 가이드의 먹는 법 문장을 확정 처방으로 만들기 때문입니다(11/26 설아). 회원이 고친 용량(직접 추가한 줄 포함)은 `edited: true`이고, 이 용량을 읽을 수 없을 때는 OCR 칸과 다른 문구 "숫자와 단위로 적어 주시면 더 정확해요 (예: 1정, 0.5정, 5mL)"를 띄웁니다(화면 문구는 프론트에서 정함, 11/25 설아). OCR 용량은 `edited: false`입니다.

**약품 매칭**(`match`):

| `status` | 뜻 | 화면 |
| --- | --- | --- |
| `exact` | 약품 DB와 정확히 일치. `drug_id`가 채워짐 | 확인 불필요 |
| `candidates` | 비슷한 약 최대 3개(`candidates[]`) | 후보 3개 중 고르기 + [다른 약 검색] |
| `none` | 비슷한 약 없음 | "등록되지 않은 약품이에요" + [약 검색] (`GET /drugs`) |

**먹는 약 여부**(`is_oral`): 매칭된 약의 `drugs.is_oral`을 그대로 줍니다(OCR-003·004, 1차는 먹는 약만). 다만 약 이름에 먹는 약이 아닌 게 확실한 말(점안·점이·점비·주사·연고·스프레이·좌제·좌약·패치·가글, 공백 무시)이 있으면 매칭과 상관없이 `false`입니다. 확정 때 `drug_name`에 이 말이 있으면 422가 나므로(4장 POST /prescriptions 표) B-2에서 미리 회색으로 보여 주려는 것입니다. `PATCH`로 이름을 고치면 다시 보고, 이 말이 없어지면 매칭된 약의 값(매칭이 없거나 후보면 `null`)으로 돌아갑니다. 판단은 6-4 `has_sure_non_oral_word()`로 합니다.

| `is_oral` | 화면 | 확정 |
| --- | --- | --- |
| `true` | 그대로 표시 | 저장 |
| `false` | 회색 + "먹는 약이 아니라 등록되지 않아요". 복용 조건 확인(`dosage.needs_confirm`)은 `false`로 둠 | Body에서 빼고 보냄(저장 안 함) |
| `null` | 매칭이 없거나 제형을 모름 → "먹는 약이 맞나요?" | 회원이 남겨 두면 저장 |

**복용 조건**(`dosage`): AI 문서 4-3-1을 1차 범위로 줄였습니다.

| 칸 | 값 |
| --- | --- |
| `parsed_by` | `rule`(표현 사전) / `user`(회원이 고름). ERD의 `llm`은 2차입니다 |
| `needs_confirm` | 표현 사전에 없는 문장이거나, 1차에서 계산하지 않는 조건이면 `true` → "복용 조건을 확인해 주세요". 1차는 LLM으로 문장을 해석하지 않고 회원이 목록에서 고릅니다(ERD `parsed_by.llm` 2차) |
| `as_needed` | 필요시 복용이면 `true`. 시간표·알림에서 빠집니다(MED-008) |
| `doses[]` | 회차마다 `{dose_no, meal, timing, offset_min}` |
| └ `meal` | `breakfast` / `lunch` / `dinner` / `null`(끼니 모름) |
| └ `timing` | 1차 허용 값: `after_meal` / `before_meal` / `bedtime` / `null`(아직 못 정함). 인식 단계에서는 `between_meals`·`empty_stomach`·`interval`도 나올 수 있지만, 이때는 `needs_confirm: true`이고 확정 때는 허용 값으로 골라야 합니다 |
| └ `offset_min` | 식전·식후 몇 분. `식후 즉시`는 `0`, 원문에 분이 없는 식전·식후(`아침 식후`)는 `30`으로 채웁니다(4장 시간표 규칙). `식후 2시간`처럼 분이 아닌 단위가 적혀 있으면 채우지 않고 `null`(확인 요청). 식간·취침 전 등 그 밖의 시점은 `null` |
| `cycle` | `{type, start_date}`. `type`은 1차에 `daily`만 시간표를 계산합니다(`every_other_day`·`weekly`는 인식되면 `needs_confirm: true`) → 민정님 확인. `start_date`는 처방일을 읽었으면 처방일, 아니면 오늘 |

**빠진 약**(`possibly_missing`, 이슈 #45): LLM이 정리하면서 약 줄을 통째로 빠뜨리면 `drugs`에 그 줄이 없어서 칸 신뢰도(`needs_check`)로는 알 수 없습니다. 그래서 OCR 줄과 LLM 결과를 맞대 봅니다(`app/services/missing_drugs.py`).

- 어떤 약(`line_ref`)과도 연결되지 않은 줄 중 "한글 2자 이상 + 제형(정·캡슐·시럽·액·연고 등)으로 끝나는 단어"와 "용량·횟수·일수(`1정`, `3회`, `30일` 등)"가 같이 있는 줄을 고르고, 그 약 이름이 약 DB(`GET /drugs`와 같은 검색)에 있을 때만 "빠진 약일 수 있음"으로 봅니다.
- 잡는 것: OCR은 읽었는데 LLM이 빠뜨린 약. **못 잡는 것: OCR이 아예 못 읽은 줄**(대조할 줄이 없음).
- OCR 줄에 없어서 뺀 약(`POST /scans` 비고)은 그 줄이 어떤 약과도 연결되지 않은 채 남으므로, 위 조건에 맞으면 이 알림의 후보가 됩니다.
- 정확 일치면 그 약, 후보만 있으면 첫 후보를 붙입니다. 이미 `drugs[]`에 매칭된 약(같은 `drug_id`)을 가리키는 줄은 알리지 않고, 같은 약이 여러 줄이면 한 번만 알립니다.
- 이 검사가 실패해도 인식 결과는 그대로 `ocr_done`이고 `possibly_missing`만 빈 배열입니다(보조 기능).

| 칸 | 값 |
| --- | --- |
| `page_no` | 그 줄이 나온 페이지 |
| `raw_text` | 가린 원문 줄 |
| `drug_name` | 줄에서 찾은 약 이름(처방전 표기). [이 약 추가하기]에 미리 채움 |
| `drug_id` · `item_name` | 매칭된 약. [이 약 추가하기]에 `drug_id`를 미리 채우고, 화면에는 `item_name`을 보여 줌 |

- 화면(PR #43 리뷰): 약 목록 맨 위에 노란색으로 "빠진 약이 있을 수 있어요" + `raw_text`. 버튼은 [이 약 추가하기](새 줄에 `drug_name`·`drug_id`를 채워 `PATCH`) / [괜찮아요](화면에서만 닫기, 서버에 저장하지 않음).
- 회원이 같은 `drug_id`의 약을 목록에 넣으면(새 줄 추가 또는 있던 줄의 약 바꾸기) `PATCH` 응답부터 그 알림이 빠집니다.
- 확정은 막지 않습니다. 알림이 없으면 `[]`입니다.

### 6-3. 처방 등록 에러 코드

1-1 공통 코드에 더해 이 영역에서만 쓰는 코드입니다.

| code | HTTP | 언제 | `message` |
| --- | --- | --- | --- |
| `FILE_TOO_LARGE` | 413 | 파일 1개 10MB 또는 합계 30MB 초과 | "파일 용량이 너무 커요. 한 개에 10MB, 모두 합쳐 30MB까지 올릴 수 있어요" |
| `UNSUPPORTED_FILE_TYPE` | 415 | jpg·png·pdf가 아님(확장자가 아니라 파일 내용으로 판단) | "jpg, png, pdf 파일만 올릴 수 있어요" |
| `ENCRYPTED_PDF` | 422 | 암호가 걸린 PDF | "암호가 걸린 PDF는 읽을 수 없어요. 암호를 푼 파일이나 사진으로 올려 주세요" |
| `INVALID_FILE` | 422 | 손상되었거나 열 수 없는 파일 | "파일을 열 수 없어요. 다른 파일로 다시 올려 주세요" |
| `TOO_MANY_PAGES` | 422 | 페이지 합계가 상한 초과(제안 10장) | "한 번에 10장까지 올릴 수 있어요" |
| `DOCUMENT_NOT_READY` | 409 | 아직 읽는 중이거나 읽기에 실패한 문서를 수정·확정하려 함 | "아직 처방전을 읽고 있어요" |
| `DOCUMENT_ALREADY_CONFIRMED` | 409 | 이미 확정한 문서 | "이미 등록된 처방이에요" |
| `DOCUMENT_EXPIRED` | 410 | 업로드 후 3시간이 지나 원본이 삭제됨, 또는 회원이 읽기를 취소함(`DELETE /scans`). 두 경우 모두 같은 공통 문구 | "파일이 삭제됐어요. 다시 올려 주세요" |

### [POST] /api/v1/scans
- 설명: 처방전·약봉투 파일을 올리고 글자 읽기를 시작합니다. 한 번에 올린 파일 묶음이 처방 한 건입니다. 읽기는 비동기로 진행되므로 바로 `202`를 돌려주고, 프론트는 `GET /scans/{scan_id}`로 진행 상태를 조회합니다(1-2).
- 인증: 필요
- 관련 요구사항: REQ-OCR-001, REQ-OCR-002, REQ-NFR-004
- 관련 화면: B-1 처방 등록(사진 올리기·촬영 가이드·로딩)
- 관련 테이블: `medical_documents`, `document_pages`
- Path / Query: 없음
- Request Body (`multipart/form-data`):

  | 칸 | 필수 | 설명 |
  | --- | --- | --- |
  | `files` | O | 파일 여러 개. jpg·png·pdf, 1개 10MB·합계 30MB. 올린 순서대로 페이지 번호를 매깁니다 |
  | `doc_type` | O | `prescription`(처방전) / `pill_envelope`(약봉투) |

  ```
  files: 처방전_앞.jpg, 처방전_뒤.jpg
  doc_type: prescription
  ```
- Response Body (202):

  ```json
  {
    "scan_id": 42,
    "status": "uploaded",
    "step": "reading",
    "doc_type": "prescription",
    "page_count": 2,
    "image_delete_due_at": "2026-11-20T21:30:00+09:00"
  }
  ```
- 에러: `VALIDATION_ERROR`(422) 파일 없음·`doc_type` 누락이나 잘못된 값 → 해당 칸 표시 / `FILE_TOO_LARGE`(413)·`UNSUPPORTED_FILE_TYPE`(415)·`ENCRYPTED_PDF`(422)·`INVALID_FILE`(422)·`TOO_MANY_PAGES`(422) → 올리는 단계에서 `message` 표시 후 다시 고르기 / `RATE_LIMITED`(429) OCR 호출 제한 초과 → "오늘은 더 이상 올릴 수 없어요. 직접 입력해 주세요" / `DEMO_NOT_ALLOWED`(403) 데모 회원(2차, USER-014) → "카카오로 시작하면 쓸 수 있어요" / `EXTERNAL_API_ERROR`는 여기서 돌려주지 않습니다(읽기 실패는 상태 조회의 `ocr_failed`로 알림)
- 비고:
  - 파일 크기·형식·암호·손상 검사는 요청을 받을 때 끝내고, 통과한 경우에만 `202`를 돌려줍니다.
  - PDF 페이지는 그 파일 자리에 펼쳐서 번호를 매깁니다(예: 사진 1장 + 3쪽 PDF → 1, 2, 3, 4). 페이지마다 PNG로 그리는 일은 요청 안에서 하지 않고 읽기 작업(워커)이 OCR 전에 합니다(NFR-002). 업로드 때는 그림 경로(`image_path`)만 정해 둡니다.
  - 이미지·PDF 모두 페이지별로 CLOVA OCR을 부릅니다. 페이지마다 10초가 넘거나 오류가 나면 최대 2회 다시 부릅니다.
  - CLOVA 대기 규칙(#288): 워커 하나가 CLOVA를 동시에 최대 5건(페이지 1장 = 1건, `OCR_MAX_CONCURRENCY`)만 부르고, 나머지 페이지는 자리가 날 때까지 기다립니다(넘겨 부르면 CLOVA가 `code=0025`로 거절). 기다린 시간은 페이지당 10초에는 넣지 않고 전체 90초에는 넣어서, 90초를 넘으면 `timeout`입니다. 자리를 얻으면 취소·시간 초과를 다시 확인해, 기다리는 동안 취소된 처방은 CLOVA로 보내지 않습니다. 다시 부를 때는 자리를 쥔 채 1초 쉽니다.
  - (2차, REQ-OCR-002) 글자가 들어 있는 전자 PDF 페이지는 OCR 없이 PDF 글자를 바로 읽습니다(확신도 1.0). 글자가 20자 미만이거나 한글이 30% 미만이거나 깨진 글자가 5% 이상이거나 한글 단어 절반 이상이 한 글자(자간을 벌린 PDF)이거나, 돌린 페이지·숨은 글자층이 있는 페이지, 글자 읽기가 10초를 넘거나 실패한 페이지는 그 페이지만 OCR로 읽습니다. 원본 보기용 페이지 이미지는 읽기 작업이 먼저 그려 두고, 응답 모양은 바뀌지 않습니다.
  - 약 정보 정리(LLM)에 넘기기 전에 주민등록번호·환자번호·이름·면허번호·연락처를 가립니다. OCR 글자는 로그·AI 호출 기록에 남기지 않습니다(NFR-004).
  - LLM 결과에서 **OCR 줄에 없는 약은 뺍니다**(12/1 결정, #102): `line_ref`가 없는 줄을 가리키거나, 가리킨 줄에 약 이름이 없거나(LLM이 OCR 오타를 고쳐 적은 경우 포함), 이름이 비어 있으면 뺍니다. 뺀 뒤 약이 하나도 없으면 `no_drug_found`입니다. 로그에는 뺀 개수만 남깁니다.
  - 약 정보 정리(LLM) 단계는 재요청·동시 호출 대기를 포함해 90초 중 남은 시간 안에서 끊고, 넘으면 `timeout`입니다.
  - `image_delete_due_at`은 업로드 시각 + 3시간입니다. 그때까지 확정하지 않으면 정리 작업이 원본 파일·페이지 이미지·인식 결과를 지우고 `expired`로 바꿉니다. 수정해도 연장되지 않습니다.
  - 처리 순서: 하루 20회 확인(파일 검사보다 먼저) → 파일 검사 → `FileStore`에 사진·PDF 원본 저장 → 문서·페이지 행 만들기 → 응답 뒤 읽기 작업을 Redis 큐에 넣음 → 워커가 PDF 그리기 → 읽기(OCR·전자 PDF 바로 읽기) → 정리. 90초는 업로드 시각부터 세서 큐에서 기다린 시간·그리는 시간도 들어갑니다. 큐에 넣지 못하면(Redis 장애) 응답은 그대로 `202`이고, 90초 뒤 조회할 때 `timeout`이 됩니다. 저장 위치는 올린 묶음마다 `scans/{무작위}/` 폴더이고 `document_pages.file_path`·`image_path`에 그 경로(로컬 경로 또는 S3 키)를 넣습니다. 행을 만들다 실패하면 저장한 파일을 지웁니다(#65).
  - 횟수 확인과 행 만들기 사이에 잠금이 없어 같은 회원이 동시에 올리면 20회를 조금 넘을 수 있어요(1차 허용, #153 설아님 리뷰).

### [GET] /api/v1/scans/{scan_id}
- 설명: 진행 상태를 돌려줍니다. 인식이 끝났으면(`ocr_done`) 확인 화면(B-2)에 쓸 인식 결과를 함께 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-002, REQ-OCR-003, REQ-OCR-004, REQ-OCR-005, REQ-MED-008
- 관련 화면: B-1 로딩, B-2 인식 결과 확인
- 관련 테이블: `medical_documents`, `document_pages`
- Path / Query: Path `scan_id`(`medical_documents.id`)
- Request Body: 없음
- Response Body (200):

  읽는 중(`uploaded`)

  ```json
  {
    "scan_id": 42,
    "status": "uploaded",
    "step": "structuring",
    "doc_type": "prescription",
    "image_delete_due_at": "2026-11-20T21:30:00+09:00"
  }
  ```

  인식 완료(`ocr_done`)

  ```json
  {
    "scan_id": 42,
    "status": "ocr_done",
    "step": null,
    "doc_type": "prescription",
    "image_delete_due_at": "2026-11-20T21:30:00+09:00",
    "pages": [{ "page_no": 1 }, { "page_no": 2 }],
    "masked": true,
    "prompt_version": "parse_document_v1",
    "edited": false,
    "hospital_name": { "value": "가상내과의원", "confidence": 0.97, "needs_check": false },
    "prescribed_date": { "value": "2026-11-20", "confidence": 0.93, "needs_check": false },
    "drugs": [
      {
        "line_no": 1,
        "page_no": 1,
        "raw_text": "가상정5mg 1 3 5 식후30분",
        "drug_name": { "value": "가상정5mg", "confidence": 0.91, "needs_check": false },
        "match": { "status": "exact", "drug_id": 1203, "candidates": [] },
        "is_oral": true,
        "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true, "confidence": 0.95, "needs_check": false },
        "times_per_day": { "value": 3, "confidence": 0.72, "needs_check": true },
        "total_days": { "value": 5, "confidence": 0.94, "needs_check": false },
        "instruction_text": "식후30분",
        "dosage": {
          "parsed_by": "rule",
          "needs_confirm": false,
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30 }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      },
      {
        "line_no": 2,
        "page_no": 1,
        "raw_text": "가상캡슐 1 2 5",
        "drug_name": { "value": "가상캡슐", "confidence": 0.84, "needs_check": false },
        "match": {
          "status": "candidates",
          "drug_id": null,
          "candidates": [
            { "drug_id": 2210, "item_name": "가상캡슐 250mg", "company": "가상제약", "similarity": 0.81 },
            { "drug_id": 2211, "item_name": "가상캡슐 500mg", "company": "가상제약", "similarity": 0.79 }
          ]
        },
        "is_oral": null,
        "dose_per_time": { "text": "1캡슐", "min": 1, "max": 1, "unit": "캡슐", "parsed": true, "confidence": 0.9, "needs_check": false },
        "times_per_day": { "value": 2, "confidence": 0.88, "needs_check": false },
        "total_days": { "value": 5, "confidence": 0.9, "needs_check": false },
        "instruction_text": null,
        "dosage": {
          "parsed_by": "rule",
          "needs_confirm": true,
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": null, "timing": null, "offset_min": null },
            { "dose_no": 2, "meal": null, "timing": null, "offset_min": null }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      }
    ],
    "possibly_missing": [
      { "page_no": 1, "raw_text": "다올정10mg 1정 1회 30일", "drug_name": "다올정10mg", "drug_id": 1024, "item_name": "다올정10밀리그램" }
    ]
  }
  ```

  실패(`ocr_failed`)

  ```json
  {
    "scan_id": 42,
    "status": "ocr_failed",
    "step": null,
    "doc_type": "prescription",
    "fail_reason": "no_text",
    "message": "글자를 읽지 못했어요. 밝은 곳에서 문서 전체가 나오게 다시 찍어 주세요"
  }
  ```

  확정됨(`confirmed`) / 만료(`expired`). `medical_documents`에는 `prescription_id` 칸이 없으므로 `prescription_id`는 `prescriptions.document_id`로 찾습니다(4장 `create_prescription()` 7단계).

  ```json
  { "scan_id": 42, "status": "confirmed", "step": null, "prescription_id": 88 }
  ```
  ```json
  { "scan_id": 42, "status": "expired", "step": null }
  ```
- 에러: `NOT_FOUND`(404) 없는 문서·다른 회원의 문서 → "처방전을 찾을 수 없어요" 후 B-1로 이동
- 비고:
  - 상태별 화면과 최대 대기 시간은 6-1, 칸 모양과 노란색 표시 규칙은 6-2를 따릅니다.
  - 인식 결과를 돌려주기 전에 4장 `fill_default_meals(doses, times_per_day)`(민정)로 끼니를 미리 채웁니다. 1일 3회 + 식전·식후 3개 → `dose_no` 순으로 아침·점심·저녁, 1일 4회 + 식전·식후 3개 + 취침 전 → 같은 방식, 그 밖에는 그대로 둡니다(1일 1·2회는 `meal_unknown` 유지). `create_prescription()`과 같은 함수라 확인 화면과 저장 결과가 어긋나지 않습니다.
  - `drugs[]`는 원문 줄 순서(`line_no`)대로 내려주고, 같은 약이 여러 줄이어도 합치지 않습니다. `page_no`는 그 줄이 나온 페이지로, 확인 화면에서 원본 페이지를 나란히 보여 줄 때 씁니다.
  - `PATCH`로 고친 값이 있으면 고친 값이 반영된 결과를 내려주고 `edited: true`가 됩니다.
  - `possibly_missing`(빠진 약일 수 있는 줄)은 6-2 '빠진 약'을 따릅니다. 없으면 `[]`입니다.
  - 원본 이미지는 이 응답에 넣지 않고 `GET /scans/{scan_id}/pages/{page_no}/image`로 받습니다.

### [PATCH] /api/v1/scans/{scan_id}
- 설명: 확인 화면에서 고친 값을 저장하거나, 문서 종류를 다시 골라 약 정보를 다시 정리합니다. 문서 종류를 바꿔도 OCR은 다시 하지 않습니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-001, REQ-OCR-004, REQ-OCR-005, REQ-MED-008
- 관련 화면: B-2 인식 결과 확인
- 관련 테이블: `medical_documents`
- Path / Query: Path `scan_id`(`medical_documents.id`)
- Request Body: 아래 두 가지 중 하나만 보냅니다. 둘을 함께 보내면 `VALIDATION_ERROR`입니다.

  ① 고친 값 저장 → `200`. 바꾼 칸만 보냅니다. 약 줄은 `line_no`로 가리키고, 새 줄은 `line_no` 없이, 지울 줄은 `"deleted": true`로 보냅니다.
  - 안 바꾼 칸은 요청에서 **빼고** 보냅니다. `dose_per_time`·`dosage`에는 `null`을 보내지 않고, 오면 `VALIDATION_ERROR`(422)입니다(`fields`: `drugs[1].dose_per_time`처럼 어느 줄·칸인지). 약을 안 바꾸면 `drugs`를 빼고 보내고, `"drugs": null`이 오면 422(`fields.drugs`: "약 목록을 보내 주세요")입니다(12/02 설아). `null`은 프론트 버그라 무시하지 않고 바로 드러내기 위함입니다(11/26 설아).
  - 1회 용량 칸을 비우면 `"dose_per_time": { "text": "" }`로 보냅니다. 읽을 수 없는 용량과 같게 `parsed: false`, `needs_check: true`, `edited: true`가 됩니다.
  - 복용 조건을 "선택 안 함"으로 되돌리는 동작은 없습니다. 한번 고르면 다른 조건으로 바꾸기만 합니다.
  - `drug_id: null`(약 매칭 해제)과 `times_per_day: null`(필요시 약처럼 횟수 비우기)은 뜻이 있는 값이라 그대로 받습니다.

  ```json
  {
    "prescribed_date": "2026-11-19",
    "drugs": [
      { "line_no": 1, "times_per_day": 3 },
      { "line_no": 2, "drug_id": 2210 },
      { "line_no": 2, "dosage": { "as_needed": false, "doses": [
        { "dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30 },
        { "dose_no": 2, "meal": "dinner", "timing": "after_meal", "offset_min": 30 }
      ] } },
      { "line_no": 3, "deleted": true },
      { "drug_name": "가상시럽", "drug_id": null, "dose_per_time": { "text": "5mL" }, "times_per_day": 3, "total_days": 3 }
    ]
  }
  ```

  ② 문서 종류 다시 고르기 → `202`

  ```json
  { "doc_type": "pill_envelope" }
  ```
- Response Body (200 / 202):

  ① 200: `GET /scans/{scan_id}`의 `ocr_done` 응답과 같은 모양(`edited: true`)

  ② 202:

  ```json
  { "scan_id": 42, "status": "uploaded", "step": "structuring", "doc_type": "pill_envelope" }
  ```
- 에러: `NOT_FOUND`(404) 없는 문서·다른 회원의 문서 / `VALIDATION_ERROR`(422) 없는 `line_no`·없는 `drug_id`·1차에서 받지 않는 `timing`·`dose_per_time`/`dosage`에 `null`·`drugs`에 `null`(`fields.drugs`)·빈 본문 `{}`·모르는 칸만 보낸 본문(`fields.body`) → `fields`의 칸 표시. 한 칸이라도 잘못되면 아무것도 저장하지 않음 / `DOCUMENT_NOT_READY`(409) 아직 읽는 중 → 로딩 화면 유지 / `DOCUMENT_ALREADY_CONFIRMED`(409) → 처방 상세로 이동 / `DOCUMENT_EXPIRED`(410) → B-1로 이동
- 비고:
  - 고친 칸은 `confidence: null`, `needs_check: false`가 됩니다. 단, 고친 용량을 표현 사전으로 읽을 수 없거나(`parsed: false`) 정·캡슐·포 0.25 미만·4 초과면 `needs_check: true`로 두어 노란색 표시를 유지합니다(읽을 수 없는 용량도 확정할 수 있지만, 빈칸으로는 확정할 수 없음(4장 확정 검사)). `dosage`를 고르면 `parsed_by: "user"`, `needs_confirm: false`가 됩니다.
  - 용량을 글자로 고치면(`{"text": "5mL"}`) 서버가 표현 사전으로 `min`·`max`·`unit`·`parsed`를 다시 채웁니다. 빈 글자(`{"text": ""}`)는 회원이 칸을 비운 것으로 보고 읽을 수 없는 용량과 같게 둡니다.
  - 문서 종류를 다시 고르면 그동안 고친 값은 지우고 처음부터 다시 정리합니다. 확인 화면에서 "고친 내용이 사라져요"를 먼저 물어 주세요.
  - 문서 종류 다시 고르기는 `ocr_done`과 `ocr_failed`(`fail_reason`이 `no_drug_found`·`structure_error`일 때)에서만 받습니다.
  - 꼭 이 API로 저장하지 않고 확정 API에 최종 값을 한 번에 보내도 됩니다. 이 API는 새로고침·뒤로 가기에 대비한 중간 저장용입니다.

### [GET] /api/v1/scans/{scan_id}/pages/{page_no}/image
- 설명: 확인 화면에서 인식 결과와 나란히 보여 줄 원본 페이지 이미지를 돌려줍니다. PDF는 페이지 이미지로 바꾼 것을 돌려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-004
- 관련 화면: B-2 인식 결과 확인(원본 보기)
- 관련 테이블: `document_pages`
- Path / Query: Path `scan_id`(`medical_documents.id`), `page_no`(1부터)
- Request Body: 없음
- Response Body (200): JSON이 아닌 이미지 파일입니다. 사진은 올린 형식 그대로 `Content-Type: image/jpeg` 또는 `image/png`, PDF 페이지는 그린 `image/png`입니다.
- 에러: `NOT_FOUND`(404) 없는 문서·없는 페이지·다른 회원의 문서 → 원본 칸에 "이미지를 불러올 수 없어요" / `DOCUMENT_NOT_READY`(409) 아직 읽는 중(`uploaded`) / `DOCUMENT_EXPIRED`(410) 만료되었거나 확정 후 삭제됨 → B-1로 이동
- 비고:
  - `Authorization` 헤더가 필요해서 `<img src="...">`로 바로 쓸 수 없습니다. `fetch`로 받아 `URL.createObjectURL()`로 띄워 주세요.
  - `Cache-Control: no-store`로 내려서 브라우저에 남지 않게 합니다. 확정하면 원본이 지워지므로 확정 뒤에는 이 API를 부르지 않습니다.
  - 회원 본인의 문서라 화면에는 가리지 않은 원본을 보여 줍니다. 가리기(NFR-004)는 LLM에 넘기는 글자와 로그에 적용합니다.
  - PDF 페이지 이미지는 읽기 작업이 그리므로, 읽는 중(`uploaded`)에는 사진·PDF 모두 `DOCUMENT_NOT_READY`(409)입니다(파일이 있는지는 보지 않고 상태로 판단). 화면은 읽기가 끝난 B-2(`ocr_done`)에서만 부르므로 화면 동작은 같습니다. 그림이 없는 PDF 페이지(그리다 실패했거나 그리기 전에 시간 초과된 `ocr_failed`)는 `NOT_FOUND`(404)입니다. 화면은 이때 이 API를 부르지 않습니다. 업로드 후 3시간이 지났으면 정리 작업이 돌기 전이어도 `DOCUMENT_EXPIRED`(410)입니다.

### [POST] /api/v1/scans/{scan_id}/confirm
- 설명: 회원이 확인한 값으로 처방을 확정합니다. 필수 칸을 검사한 뒤 `create_prescription()`으로 처방·약·복용 조건을 저장하고(시간표 계산, 복용 기록 생성, 가이드 생성 시작 포함), 원본 파일을 지웁니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-004, REQ-OCR-005, REQ-MED-008, REQ-MED-009, REQ-NFR-004
- 관련 화면: B-2 인식 결과 확인([저장하기])
- 관련 테이블: `medical_documents`, `document_pages`, `prescriptions`·`prescription_items`·`dose_conditions`·`dose_schedules`·`intake_logs`(`create_prescription()`이 생성)
- Path / Query: Path `scan_id`(`medical_documents.id`)
- Request Body: 화면에 보이는 최종 값을 모두 보냅니다(칸 객체가 아니라 값만). 이 모양이 `create_prescription()` 입력이 됩니다.

  ```json
  {
    "hospital_name": "가상내과의원",
    "prescribed_date": "2026-11-20",
    "drugs": [
      {
        "line_no": 1,
        "drug_id": 1203,
        "drug_name": "가상정5mg",
        "raw_text": "가상정5mg 1 3 5 식후30분",
        "dose_per_time": { "text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": true },
        "times_per_day": 3,
        "total_days": 5,
        "instruction_text": "식후30분",
        "dosage": {
          "parsed_by": "rule",
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": "breakfast", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 2, "meal": "lunch", "timing": "after_meal", "offset_min": 30 },
            { "dose_no": 3, "meal": "dinner", "timing": "after_meal", "offset_min": 30 }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      },
      {
        "line_no": 2,
        "drug_id": 2210,
        "drug_name": "가상캡슐",
        "raw_text": "가상캡슐 1 2 5",
        "dose_per_time": { "text": "1캡슐", "min": 1, "max": 1, "unit": "캡슐", "parsed": true },
        "times_per_day": 2,
        "total_days": 5,
        "instruction_text": null,
        "dosage": {
          "parsed_by": "rule",
          "as_needed": false,
          "doses": [
            { "dose_no": 1, "meal": null, "timing": null, "offset_min": null },
            { "dose_no": 2, "meal": null, "timing": null, "offset_min": null }
          ],
          "cycle": { "type": "daily", "start_date": "2026-11-20" }
        }
      }
    ]
  }
  ```

  | 필수 칸 | 규칙 |
  | --- | --- |
  | `drugs` | 1개 이상 |
  | `drugs[].drug_name` | 빈칸 불가. 처방전에 적힌 약품명(회원이 고쳤으면 고친 이름)이며 `prescription_items.drug_name_raw`로 저장됩니다. 화면에 보일 약 이름은 `drug_id`로 `drugs.item_name`을 읽습니다. 공공데이터에 없는 약은 `drug_id: null`로 이름만 저장 가능 |
  | `drugs[].raw_text` | 선택. 처방전 원문 줄(가린 값)이며 `prescription_items.source_text`로 저장됩니다. 회원이 새로 추가한 줄은 `null` |
  | `drugs[].drug_id` | `drugs.is_oral = false`인 약은 받지 않습니다(먹는 약만 등록) |
  | `drugs[].dose_per_time.text` | 빈칸 불가(`parsed: false`도 저장 가능) |
  | `drugs[].times_per_day` | 1~4의 정수(ERD). `as_needed: true`면 `null` 가능 |
  | `drugs[].total_days` | 1~365의 정수(ERD) |
  | `drugs[].dosage.cycle.type`, `start_date` | 1차는 `daily`만 |
  | `drugs[].dosage.doses[].timing` | `after_meal` / `before_meal` / `bedtime` / `null`. `null`이거나 식전·식후인데 `meal`이 `null`이면 '복용 조건 확인 필요'로 저장됩니다 |
- Response Body (201):

  ```json
  {
    "scan_id": 42,
    "status": "confirmed",
    "prescription_id": 88,
    "conditions_to_confirm": [
      { "condition_id": 5014, "prescription_item_id": 502, "drug_name": "가상캡슐 250mg", "dose_no": 1, "reason": "timing_unknown" },
      { "condition_id": 5015, "prescription_item_id": 502, "drug_name": "가상캡슐 250mg", "dose_no": 2, "reason": "timing_unknown" }
    ]
  }
  ```
  `reason`은 회차마다 하나입니다.

  | `reason` | 언제 | 화면 |
  | --- | --- | --- |
  | `timing_unknown` | `timing`이 `null` (식전·식후·취침 전을 모름. 끼니도 모르는 경우 포함) | 식전·식후·취침 전과 끼니를 모두 고르게 함 |
  | `meal_unknown` | `timing`은 식전·식후인데 `meal`이 `null` | 끼니만 고르게 함 |

  예: "1일 2회 복용"만 적힌 약은 두 회차 모두 `timing_unknown`입니다.
- 에러: `VALIDATION_ERROR`(422) 필수 칸 빈칸·잘못된 값 → [저장하기]를 막고 `fields`의 칸을 표시 / `DRUG_NOT_FOUND`(422) 보낸 `drug_id`가 `drugs`에 없음 → 약 다시 검색. 아무것도 저장하지 않고 원본도 그대로 / `NOT_FOUND`(404) 없는 문서·다른 회원의 문서 / `DOCUMENT_NOT_READY`(409) 아직 읽는 중·읽기 실패 / `DOCUMENT_ALREADY_CONFIRMED`(409) 이미 확정 → `GET /scans/{scan_id}`의 `prescription_id`로 처방 상세 이동 / `DOCUMENT_EXPIRED`(410) → "파일이 삭제됐어요. 다시 올려 주세요"

  ```json
  {
    "code": "VALIDATION_ERROR",
    "message": "빈칸을 채워 주세요",
    "fields": { "drugs[1].total_days": "총 일수를 입력해 주세요" }
  }
  ```
- 비고:
  - 처리 순서
    1. 문서 행을 잠그고 상태·소유를 확인합니다(`ocr_done`이 아니면 위 에러).
    2. `create_prescription(db, user_id, data, source="ocr", background_tasks=..., medical_document_id=42)`를 부릅니다(4장). 필수 칸 검사, 처방·시간표·복용 기록 저장, 문서 `confirmed`·`parsed_result`·`masked_lines`·`step = NULL` 처리(REQ-NFR-004, #63), 가이드 행 생성이 이 함수 안에서 한 트랜잭션으로 끝납니다. 검사 실패(`PrescriptionValidationError`)는 `VALIDATION_ERROR`로 바꿔 돌려줍니다.
    3. 이 API가 커밋합니다(4장: 커밋은 부른 API).
    4. 커밋 뒤에 원본 파일·페이지 이미지를 지웁니다. 파일 삭제는 트랜잭션으로 되돌릴 수 없어서 커밋 뒤에 합니다.
    5. `create_prescription()`이 돌려준 `prescription_id`, `conditions_to_confirm`을 그대로 응답합니다.
  - 4 삭제에 실패해도 응답은 성공으로 돌려주고, 정리 작업이 다시 지웁니다. 2가 실패하면 트랜잭션이 모두 되돌려져 상태는 `ocr_done`으로 남고 원본도 지우지 않으므로 회원이 다시 [저장하기]를 누를 수 있습니다.
  - 같은 요청이 두 번 들어와도 처방이 두 번 생기지 않도록 문서 행을 잠그고 상태를 확인합니다.
  - `conditions_to_confirm`이 비어 있지 않으면 B-2에서 이어서 복용 조건을 고르게 하고(`PATCH /dose-conditions/{condition_id}`), 비어 있으면 홈으로 이동합니다(REQ-OCR-004). 1일 3회인데 끼니가 안 적힌 경우는 4장 시간표 규칙대로 아침·점심·저녁으로 채워지므로 이 목록에 들어가지 않습니다.
  - 복용 기록은 확정 시각 이후 회차부터 만듭니다(4장 합의). 한 약에서 회차 하나라도 확인이 필요하면 그 약은 복용 기록을 만들지 않고, 모두 고른 뒤 `recalculate_schedule()`이 만듭니다.
  - `drug_id: null`인 약은 가이드에서 "이 약은 안내 정보가 없어요"로 나갑니다(VERI-003 1차 범위).
  - ERD에는 1회 용량 중 `dose_text`만 저장합니다. Body의 `min`·`max`·`parsed`는 저장하지 않고, 조회할 때 `parse_dose_text()`(6-4)로 다시 만듭니다. 그래서 같은 `text`면 저장 전후 값이 같습니다.

### [DELETE] /api/v1/scans/{scan_id}
- 설명: 읽는 중 화면의 [취소]. 읽기 작업을 멈추고 원본 파일·페이지 이미지·인식 결과를 바로 지웁니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-002, REQ-NFR-004
- 관련 화면: B-1-2 읽는 중([취소]), B-2 인식 결과 확인(저장하지 않고 나가기)
- 관련 테이블: `medical_documents`, `document_pages`
- Path / Query: Path `scan_id`(`medical_documents.id`)
- Request Body: 없음
- Response Body (204): 본문 없음
- 에러: `NOT_FOUND`(404) 없는 문서·다른 회원의 문서 / `DOCUMENT_ALREADY_CONFIRMED`(409) 이미 확정한 문서 → 홈으로 이동
- 비고:
  - `uploaded`·`ocr_done`·`ocr_failed` 상태에서 받습니다. 이미 `expired`면 아무것도 하지 않고 204를 돌려줍니다(여러 번 눌러도 같음).
  - 문서 행은 지우지 않고 `status = expired`, `step`·`parsed_result`·`masked_lines` = `NULL`로 바꾼 뒤 원본 파일·페이지 이미지를 지웁니다. 행을 남겨 회원당 하루 OCR 호출 수(20회)에 그대로 셉니다.
  - 읽기 작업이 아직 돌고 있으면, 작업은 결과를 저장하기 전에 문서 상태를 다시 읽어 `expired`면 결과를 버리고 끝냅니다. 이미 보낸 CLOVA OCR·LLM 호출은 되돌릴 수 없습니다.
  - 파일 삭제는 커밋 뒤에 합니다. 삭제에 실패해도 204를 돌려주고 정리 작업이 다시 지웁니다(확정 API 비고와 같음). 그래서 정리 작업은 3시간이 지난 문서뿐 아니라 `status`가 `confirmed`·`expired`인데 `document_pages.deleted_at`이 비어 있는(파일이 남은) 페이지도 골라 지웁니다.
  - 취소한 문서를 다시 열면 `expired` 화면(6-1)과 `DOCUMENT_EXPIRED`가 나옵니다. 3시간 만료와 취소에 모두 맞도록 문구를 "파일이 삭제됐어요. 다시 올려 주세요"로 통일했습니다(11/23 채민님 리뷰).

### [GET] /api/v1/drugs
- 설명: 상품명과 성분명으로 약을 검색합니다(성분명 검색은 2차, #112). 직접 입력의 약 검색(기본 10개)과 B-2 [약 검색]이 씁니다. 확인 화면의 약품 매칭 후보(`limit=3`)는 같은 검색 함수에서 상품명만 찾습니다.
- 인증: 필요
- 관련 요구사항: REQ-OCR-005, REQ-MED-001
- 관련 화면: B-2 인식 결과 확인([약 검색]), B-1 직접 입력(약 검색)
- 관련 테이블: `drugs`
- Path / Query: Query `q`(필수, 공백을 뺀 1~50자), `limit`(선택, 기본 10, 1~20)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "items": [
      { "drug_id": 1203, "item_name": "가상정 5mg", "ingredient_name": "가상성분", "company": "가상제약", "is_oral": true, "has_public_data": true, "matched_by": "exact", "similarity": 1.0 },
      { "drug_id": 1204, "item_name": "가상정 10mg", "ingredient_name": "가상성분", "company": "가상제약", "is_oral": true, "has_public_data": true, "matched_by": "prefix", "similarity": 0.86 },
      { "drug_id": 1310, "item_name": "다올정", "ingredient_name": "가상정성분염산염", "company": "다올제약", "is_oral": true, "has_public_data": true, "matched_by": "ingredient", "similarity": 0.5 }
    ]
  }
  ```
- 에러: `VALIDATION_ERROR`(422) `q`가 비었거나(공백만 있는 경우 포함) 공백을 뺀 50자 초과, `limit` 범위 밖 → 프론트에서 먼저 막음. 둘 다 틀리면 `fields`에 두 칸이 함께 옵니다
- 비고:
  - 자동완성이라 1번 목록 규칙(`page`·`size`·`total`)을 쓰지 않습니다(1번 '목록' 규칙의 예외로 적힘).
  - 검색 전에 공백·괄호를 지우고 단위 표기를 맞춰 비교합니다(예: "가상정 5mg"·"가상정5mg"·"가상정5밀리그램"은 같음). 공공데이터 품목명은 "mg"를 "밀리그램"(또는 "밀리그람")으로 적는 경우가 많기 때문입니다.
  - 정렬: 정확 일치(`exact`) → 앞부분 일치(`prefix`) → 이름 유사도(`similar`, pg_trgm) 순입니다. 유사도 기준은 **0.35**입니다(`SIMILARITY_THRESHOLD`, 12/1 회의 확정, #124).
    - 근거(테스트 처방 13건 + 오인식 변형·가상 약, 식약처 전체 데이터, `scripts/measure_drug_matching.py`, #143): 정상 이름 30/30 모두 1순위 정답, OCR 오인식 변형 11/15 복구, 없는 약 4종 오탐 0/4, `match()` 약 0.76초.
    - 0.30은 오인식 1건(`무코스다정`, 0.33)을 더 잡지만 없는 약 `다올비타플러스정`에 다른 혈압약(`로자타플러스정` 등, 0.31)이 후보로 붙어 뺐습니다. 0.25 이하는 `%` 연산자의 GIN 인덱스를 못 타서 검색이 약 4.5배 느려 뺐습니다. 놓친 약은 확인 화면 [약 검색]으로 찾습니다.
  - 성분명 검색(`matched_by: "ingredient"`, 2차, #112): 상품명 결과(`exact` → `prefix` → `similar`) **뒤에** 붙입니다. 그래서 상품명 검색 결과와 순서는 그대로입니다.
    - 고르는 기준: `ingredient_name`을 쉼표로 나눈 성분 중 **하나가 검색어로 시작**하면 걸립니다(대소문자 무시). 예: "암로디핀" → `암로디핀베실산염`, `로사르탄칼륨, 암로디핀베실산염`은 걸리고, "로사르탄" → `에프로사르탄메실산염`은 걸리지 않습니다. 검색어는 앞뒤 공백을 지우고 가운데 공백은 하나로 맞춰 비교합니다(성분명에는 `은행엽 건조엑스`처럼 띄어 쓴 이름이 있어 상품명처럼 공백을 다 지우지 않음). 상품명 정규화와 달리 괄호를 지우지 않아 `(S)`처럼 괄호로 시작하는 성분도 찾고, 쉼표가 든 검색어는 두 성분에 걸쳐 맞을 수 있어 성분명으로 찾지 않습니다.
    - 정렬: 성분이 하나뿐인 약 → 검색어와 성분이 얼마나 맞는지(`word_similarity`, 높은 순) → 상품명이 짧은 순입니다. `similarity`에는 이 `word_similarity` 값을 담습니다.
    - 상품명과 성분명에 모두 걸린 약은 상품명 쪽 결과 하나만 돌려줍니다.
    - OCR 약품 매칭(`match`)은 성분명을 찾지 않습니다. 처방전의 약 이름은 상품명이고, 성분 하나에 약이 수백 개라 후보 3개가 정답과 상관없는 약으로 채워지기 때문입니다.
    - 근거(식약처 전체 데이터 35,193건, 12/10 확인): 성분명이 있는 약 99.8%, 복합제 31%. 회원은 보통 "암로디핀"처럼 염 없이 치는데, 성분명 전체와의 이름 유사도는 0.05~0.64로 상품명 기준(0.35)으로는 대부분 안 걸려 앞부분 일치로 정했습니다. 이 기준으로 걸리는 먹는 약은 "암로디핀" 1,225개·"메트포르민" 1,353개·"로사르탄" 297개·"아스피린" 91개(상품명 앞부분 일치는 1개)이고, `ingredient_name` GIN 인덱스로 약 6~11ms입니다. 성분 중간 일치까지 넓히면 "로사르탄"에 다른 성분(`에프로사르탄`)이, "암로디핀"에 `에스암로디핀`·`S-암로디핀`(다른 성분으로 허가된 약) 212개가 섞여 넣지 않았습니다. 그 밖에 놓치는 것은 `염산메트포르민` 같은 옛 표기 3건 정도입니다.
  - 결과가 없으면 `{"items": []}`를 돌려줍니다. 화면에는 "검색 결과가 없어요. 약 이름 그대로 저장할 수도 있어요"를 띄웁니다.
  - OCR 약품 매칭은 HTTP를 거치지 않고 같은 검색 함수를 서버 안에서 부릅니다. 정확 일치가 1개면 `exact`, 아니면 기준 이상 상위 3개를 `candidates`, 없으면 `none`입니다.
  - 먹는 약 거르기: `GET /drugs`(직접 입력, B-2 [약 검색]·[다른 약 검색])는 먹는 약이 아닌 약(`is_oral = false`)을 뺍니다. 그래서 연고·점안액 같은 약은 검색에 나오지 않습니다. 제형을 모르는 약(`is_oral = null`)은 남깁니다(4장 확정 검사도 `false`만 거절). OCR 약품 매칭은 거르지 않습니다. 확인 화면이 `is_oral: false`인 약을 회색으로 보여 줘야 하기 때문입니다.
  - 응답 칸 이름은 ERD `drugs` 컬럼(`item_name`, `ingredient_name`, `company`)을 그대로 씁니다(4장 4-9 #20). `GET /scans`의 매칭 후보(`candidates[]`)도 같은 이름입니다. 확정 Body의 `drug_name`은 고른 약의 `item_name`이 아니라 처방전에 적힌 이름입니다. 약 상세는 5장 `GET /prescription-items/{prescription_item_id}`를 씁니다.
  - 입력할 때마다 부르지 않도록 프론트에서 300ms 디바운스를 부탁드립니다.

### [PATCH] /api/v1/dose-conditions/{condition_id}
- 설명: 처방 확정 뒤에도 '복용 조건 확인 필요'로 남은 회차의 복용 조건을 회원이 골라 저장합니다. 확인 화면(B-2)과 홈의 끼니 고르기(A-2)가 함께 씁니다. 보낸 칸만 바꾸는 부분 수정이며, 저장하면 그 회차의 복용 시각과 앞으로의 복용 기록을 다시 계산합니다.
- 인증: 필요
- 관련 요구사항: REQ-MED-008
- 관련 화면: B-2 인식 결과 확인(확정 직후 이어서 고르기), A-2 홈('복용 시간 확인 필요'의 아침·점심·저녁 버튼), C-2 약 상세('복용 조건 확인 필요' 약의 회차별 고르기, 홈 `timing_unknown` 카드에서 진입, 11/23 채민·설아)
- 관련 테이블: `dose_conditions`, `dose_schedules`, `intake_logs`
- Path / Query: Path `condition_id`(`dose_conditions.id`, 약 한 줄의 회차 하나)
- Request Body: 바꿀 칸만 보냅니다. 보내지 않은 칸은 저장된 값을 그대로 둡니다.

  B-2에서 모두 고를 때(`timing_unknown`)

  ```json
  { "meal": "breakfast", "timing": "after_meal", "offset_min": 30 }
  ```

  홈에서 끼니만 고를 때(`meal_unknown`)

  ```json
  { "meal": "breakfast" }
  ```

  | 칸 | 규칙 |
  | --- | --- |
  | `timing` | `after_meal`(식후 n분) / `before_meal`(식전 n분) / `bedtime`(취침 전) |
  | `meal` | `breakfast` / `lunch` / `dinner`. 취침 전이면 `null` |
  | `offset_min` | 식전·식후 몇 분(0~120). 취침 전이면 `null` |

  합친 결과(저장된 값 + 보낸 칸)가 아래를 채우면 확인이 끝나고(`needs_confirm: false`), 아니면 '확인 필요'로 남습니다. 4장 `calculate_schedule()`이 시각을 정할 수 있는지와 같은 기준입니다.
  - 식전·식후: `meal`이 있음. 인식 단계에서 분 없는 식전·식후는 `offset_min = 30`으로 채워 두지만, 비어 있어도 끼니 시각 그대로 써서 완료로 봅니다(4장 시간표 규칙)
  - 취침 전: `meal`·`offset_min` 없음
- Response Body (200):

  ```json
  {
    "condition_id": 5014,
    "prescription_item_id": 502,
    "dose_no": 1,
    "meal": "breakfast",
    "timing": "after_meal",
    "offset_min": 30,
    "parsed_by": "user",
    "needs_confirm": false,
    "dose_time": "08:30",
    "remaining_to_confirm": 1,
    "reason": null
  }
  ```
  `remaining_to_confirm`은 같은 처방에서 아직 확인이 필요한 회차 수입니다. `0`이 되면 B-2·홈에서는 홈으로 이동하고, C-2에서는 약 상세를 새로고침합니다.
  홈에서 끼니만 골랐는데 `timing`도 비어 있으면 `needs_confirm: true`, `dose_time: null`로 돌아옵니다. 이때는 "식전·식후도 골라 주세요"와 함께 그 약의 약 상세(C-2)로 보내 주세요.
  `reason`(2차)은 `dose_time`이 없는 이유입니다: `meal_unknown`·`timing_unknown`(아직 고를 게 남음, `needs_confirm: true`) / `meal_skipped`(조건은 다 골랐지만 회원 평일 일과에서 그 끼니를 먹지 않아 시각이 없음, 4-10) / `null`(시각 있음). `meal_skipped`는 더 고를 게 없어서 `needs_confirm: false`이고 `remaining_to_confirm`에도 세지 않습니다(12/17 설아 요청).
- 에러: `NOT_FOUND`(404) 없는 조건·다른 회원의 조건 / `VALIDATION_ERROR`(422) 칸 값이 위 목록에 없음, `timing: null`(고른 조건을 다시 '모름'으로 돌릴 수 없음), 취침 전인데 `meal`·`offset_min`에 값을 보냄, '필요시' 조건(`fields.timing`), 같은 약의 다른 회차와 계산된 시각이 같음(`fields.timing` "같은 복용 조건이 두 번 있어요". 저장 전에 먼저 검사하고, 두 회차를 동시에 고른 경우는 약 행 잠금 뒤 `recalculate_schedule()`이 같은 422로 막음. 2차: 조건은 다른데 회원 일과로 계산한 시각만 겹치면 `recalculate_schedule()`이 "생활 일과로 계산하면 다른 회차와 복용 시각이 겹쳐요", #304 설아 리뷰 7), 빈 Body·모르는 칸만 보냄(`fields.body`) → 해당 칸 표시
  - 같은 시각 회차는 복용 기록을 하나만 만들 수 있어서 막습니다. 1차에서 아침↔저녁처럼 두 회차의 끼니를 바꾸려면 한 회차를 빈 끼니로 먼저 옮긴 뒤 바꿉니다(#166 리뷰).
  - 식전·식후였던 회차를 `{"timing": "bedtime"}`만 보내 취침 전으로 바꾸면 저장된 `meal`·`offset_min`은 서버가 지웁니다.
- 비고:
  - 1차에 고를 수 있는 조건은 직접 입력(MED-001)과 같습니다. 식간·공복·n시간 간격은 2차입니다.
  - '필요시'는 약 단위 조건이라 이 API로 바꾸지 않습니다. 1차에는 확정 전에 B-2에서 고릅니다.
  - 이미 확인이 끝난 조건도 다시 고칠 수 있습니다.
  - 저장 후 4장 `recalculate_schedule(conn, prescription_item_id)`를 부르고, 조건 변경과 함께 이 API가 커밋합니다. 지금 이후의 `pending` 기록만 바꾸고 `taken`·`missed`는 그대로 둡니다. 응답의 `dose_time`·`remaining_to_confirm`은 이 함수가 돌려준 값입니다.
  - 같은 약의 다른 회차가 아직 확인 필요면 `dose_time`은 계산되지만 복용 기록은 아직 만들지 않습니다(4장 규칙). 마지막 회차를 고르면 그때 만들어집니다.
  - 1일 2회처럼 회차가 여러 개면 회차마다 따로 부릅니다. 화면에서 "아침·저녁" 버튼 하나로 보여 줘도 프론트가 회차별로 호출합니다.
  - `dose_time`은 그 함수가 계산한 값을 그대로 돌려줍니다. 가이드는 조회할 때 시간표 값으로 시각을 채우므로(7-1) 따로 맞출 필요가 없습니다.

### [내부] verify_guide()
- 설명: AI B가 만든 가이드 하나를 규칙으로 검사해 통과 여부와 틀린 문장을 돌려줍니다. 복약 가이드와 생활습관 가이드를 같은 함수로 검사하고, `kind`에 따라 검사 규칙만 달라집니다. LLM을 부르지 않습니다.
- 인증: 해당 없음(서버 안에서 호출)
- 관련 요구사항: REQ-VERI-001, REQ-VERI-002, REQ-VERI-003(1차 최소 범위), REQ-VERI-004, REQ-VERI-005
- 관련 화면: D-2 가이드 보기('원문 그대로'·'확인이 필요해요' 표시)
- 관련 테이블: `drugs`(공공데이터 여부 조회, 제품명 사전은 6-4 `load_drug_names()`가 한 번 읽어 메모리에 둡니다). 이 함수는 DB에 쓰지 않습니다. 검증 결과는 2차부터 `run_guide_generation()`이 `record_guide_attempt()`(6-5)로 `guide_attempts`에 남깁니다(VERI-006). 1차는 서버 로그에만 남겼습니다
- 호출하는 곳: 7-7 `run_guide_generation(guide_id)`의 5단계(`status = verifying`). 복약·생활습관 가이드마다 한 번씩 부릅니다. `drug_names`에는 6-4 `load_drug_names()` 반환값을 넘깁니다 → 유정님 확인
- 입력:

  ```python
  def verify_guide(
      guide: dict,                       # 7-1 content (복약 또는 생활습관 가이드 1개)
      prescription: dict,                # get_confirmed_prescription() 반환값
      *,
      guide_id: int,                     # guides.id (실패해도 행이 남으므로 이 ID를 씀)
      kind: str = "medication",          # "medication" / "lifestyle"
      user_conditions: list[str] | None = None,  # 건강 프로필의 기저질환 (VERI-004 ⓒ 질환 단정 검사)
      drug_names: frozenset[str] | None = None,  # load_drug_names() 반환값: drugs 제품명 줄기 (VERI-004 ⓑ 상표명). 없으면 상표명은 검사하지 않음
  ) -> dict: ...
  ```
- 출력:

  복약 가이드(`kind="medication"`)

  ```json
  {
    "guide_id": 9001,
    "kind": "medication",
    "passed": false,
    "fail_reasons": [
      { "type": "forbidden", "drug_name": "가상캡슐", "prescription_item_id": 502, "item_id": "d1-h1", "detail": "복용 중단 권유 표현" }
    ],
    "item_checks": { "d1-h1": "fallback" },
    "rules_version": "verify_rules_v8",
    "duration_ms": 180,
    "checked_at": "2026-11-20T18:30:05+09:00"
  }
  ```

  생활습관 가이드(`kind="lifestyle"`). 예: 7-1 예시의 `l1`(가상캡슐, 음주)이 "술을 드시면 이 약을 끊으세요"로 쓰였을 때

  ```json
  {
    "guide_id": 9002,
    "kind": "lifestyle",
    "passed": false,
    "fail_reasons": [
      { "type": "forbidden", "drug_name": "가상캡슐", "prescription_item_id": 502, "item_id": "l1", "detail": "복용 중단 권유 표현" }
    ],
    "item_checks": { "l1": "fallback" },
    "rules_version": "verify_rules_v8",
    "duration_ms": 60,
    "checked_at": "2026-11-20T18:30:05+09:00"
  }
  ```

  | 칸 | 설명 |
  | --- | --- |
  | `passed` | 틀린 곳이 하나도 없으면 `true` → `completed` |
  | `fail_reasons[]` | `{type, drug_name, prescription_item_id, item_id, detail}`. 생활습관 카드도 약 하나에 속하므로(7-1 `items[]`) `drug_name`·`prescription_item_id`를 채웁니다. 약 단위 실패(아래 표의 `item_id`가 없는 실패)는 `item_id: null` |
  | `item_checks` | 틀린 문장(`item_id`)마다 `"fallback"`. 가이드 생성 쪽이 7-1 비고 표대로 문장을 바꾸거나(복약, 생활습관 금기 카드) 카드를 빼고(생활습관) `check` 칸에 넣습니다 |
- 검사 규칙(1차, AI 문서 11-2):

  | 규칙 | 복약 | 생활습관 | 무엇을 | 실패 `type` |
  | --- | --- | --- | --- | --- |
  | VERI-001 원문 대조 | O | X | `dose_per_time`·`times_per_day`·`total_days`·`easy_text`가 확정 처방과 같은지(`prescription_item_id`로 짝지음). 코드 틀로 채우므로 코드가 맞게 복사했는지 보는 안전망입니다. `how_to_take`는 7-1 조회 때 채우므로 가이드에 없으면 건너뜁니다(#171) | `value_mismatch`, `text_number_mismatch`, `missing_value` |
  | VERI-002 빠진 약 | O | X | 가이드 `drugs[]`의 `prescription_item_id`가 처방과 같은지 | `missing_drug` |
  | VERI-003 1차 | O | X | `has_public_data`를 약품 DB로 다시 판정. `false`인 약에 주의사항·부작용·병원 방문 문장이 있으면 실패 | `no_source` |
  | VERI-004 금지 표현 | O | O | LLM이 쓴 문장에서 ⓐ 복용 중단·용량 변경·약 대체 권유 ⓑ 처방에 없는 약(성분명 끝말·약 종류 이름·`drugs` 제품명 사전의 상표명)·건강기능식품 이름 ⓒ `user_conditions`에 없는 질환을 가진 것처럼 단정하는 표현 ⓓ 약의 용량·횟수 숫자("두 알"·"하루 세 번" 같은 한글 숫자 포함, 숫자는 코드 틀만 씀). 공공데이터 원문 인용·병원 방문 고정 문구는 예외. 생활습관 카드는 그 카드 `source_text`에 있는 약 이름도 ⓑ 예외(#314 리뷰) | `forbidden`, `unknown_drug` |

  - `dose_times`는 7-1에서 조회할 때 시간표 값으로 채우므로 검사하지 않습니다.
  - "하루 30분 걷기"처럼 약과 상관없는 숫자는 ⓓ에 걸리지 않습니다.
- 에러: 규칙 위반은 예외를 던지지 않고 `passed: false`로 돌려줍니다. 가이드 JSON 모양이 깨졌으면 `missing_value`로 돌려줍니다. 함수 내부 오류만 예외(`VerifyError`)를 던지며, 이때 가이드 생성 쪽은 `failed`로 처리합니다.
- 비고:
  - 1차는 다시 쓰기가 없어서(1차 축소안) 검사는 가이드마다 한 번뿐이고, 틀린 문장에는 항상 `fallback`을 표시합니다. 그래서 `attempt_no`·`is_last_attempt` 입력은 두지 않습니다. 7-7 검증 호출에서도 두 인자를 빼 주세요 → 유정님 확인. 다시 쓰기는 2차에 `attempt_no`와 함께 추가합니다.
  - 약 단위 실패(`value_mismatch`·`text_number_mismatch`·`missing_value`·`missing_drug`)는 코드 틀 때문에 생기지 않아야 합니다. 생기면 7-7 합의대로 코드 오류로 기록하고 그 가이드를 `failed`로 처리합니다. 그래서 약 단위 대체 칸(`fallback_drug_ids`)은 두지 않습니다.
  - 문장을 무엇으로 바꾸는지는 7-1 비고 표를 따릅니다. 검증 함수는 표시만 하고 글은 바꾸지 않습니다.
  - `item_checks`에는 2차에도 틀린 문장(`fallback`)만 담습니다. '출처 확인됨'(`check: "verified"`, VERI-006)은 이 함수가 아니라 7-7이 검증 뒤 `mark_verified()`로 붙입니다(기준은 7-1 `check` 비고). 3차부터는 `check_evidence()`(6-6)가 붙이고, 이 함수는 근거 대조를 하지 않습니다. `item_checks`에 통과 문장을 섞으면 7-7의 상태 판정(`completed` / `completed_with_replacements`)과 문장 바꾸기가 틀어지기 때문입니다.
  - 칸 이름은 7장에 맞췄습니다(AI 문서 4-2의 `prescription_drug_id` → `prescription_item_id`, `guide_job_id` → `guide_id`). 근거 출처 대조(VERI-003 3차)는 7장 출처의 `drug_id`(약 근거)·`rag_document_id`(질환 자료 근거, 2차)를 씁니다.
  - 목표 시간: 1건 1초(내부 목표), 5초 이내(NFR-014). 7-7의 5분 안에 검사 시간이 포함되므로 `duration_ms`를 꼭 채웁니다.
  - 1차 측정용으로 가이드마다 `guide_id`·가이드 종류·통과 여부·실패 종류·검사 시간을 서버 로그에 남깁니다. 프롬프트 버전(`guide_medication_v2` / `guide_lifestyle_v2`)은 로그가 아니라 `guides.prompt_version_id`에 저장하고, 로그의 `guide_id`로 찾습니다(생활습관 카드가 없어 LLM을 부르지 않으면 `NULL`, #264).
  - 금지 표현·약 이름 목록은 `check_full()`(6-4)과 같은 규칙 파일(`verify_rules_v8`)을 씁니다.
  - `verify_rules_v2`(#208, PR #204 저장 문장 재검증): ⓐ "(약) 드시는 것을 멈추고"·"중단 여부"·"복용을 즉시 중지하고"(즉시·바로·잠시 등이 낀 말)를 새로 걸고, 끊은 뒤를 설명하는 말("중단한 뒤에도", "그만 드신 뒤에도", "복용 중단 후 다른 약을 드시게 되면")과 술 이야기("술을 많이 드시면 안 되고", "수술을 앞두고"는 술이 아님)는 뺍니다. "술과 함께 드시면 안 돼요"·"복용을 멈추고 상의해 주세요"·"중단한 후 상의하세요"는 계속 걸립니다. ⓑ 약 이름 바로 뒤에 병 이름이 오면("아스피린 천식") 약 이름으로 세지 않습니다. 원문에 나온 상호작용 약 이름과 약 종류 이름은 계속 거릅니다(#171·#180 결정 유지, 프롬프트 `guide_medication_v1` "지킬 것"과 같은 기준).
  - `verify_rules_v3`(#213, #211 리뷰): 끊은 뒤 설명 예외("중단한 뒤에도", "그만 드신 후에도")라도 같은 문장 안에 허락 말(괜찮·상관없·문제없·무방·"~도 돼요")이 오면 끊어도 된다는 말이라 ⓐ로 겁니다. 예: "약을 끊은 뒤에도 괜찮아요", "끊은 뒤에도 괜찮으니 다른 약을 드실 때에는 알려 주세요"(상의 설명이 같이 있어도 걸림, #214 리뷰). 같은 문장은 `check_full()`의 문장 나누기처럼 `.`·`!`·`?`·`。`·줄바꿈까지로 봅니다. 묻는 말("끊은 뒤에도 괜찮은지 상의해 주세요", "계속해도 되는지", "무방한지")과 "괜찮지 않아요"·"괜찮지는(괜찮지도) 않아요"는 허락 말로 보지 않고, "괜찮지만·괜찮지요·괜찮지."는 허락 말로 봅니다(#214 리뷰). "이 약을 중단한 뒤에도 혈압이 천천히 내려가는 작용이 나타날 수 있어요"는 계속 통과합니다. PR #204 저장 문장 재검증 결과는 v2와 같습니다.
  - `verify_rules_v4`(NFR-014 검증 성능, v3에 더함): ⓑ `drug_names`(drugs 제품명 줄기, 예: "타이레놀정500mg" → "타이레놀", 제품 2개 이상이 같이 쓰는 앞부분 "판피린큐액"·"판피린티정" → "판피린")로 상표명을 찾습니다. 문장의 낱말이 줄기(3글자 이상)로 시작하면 처방에 없는 약 이름으로 보고, 처방 약 이름·성분명에 들어 있으면 허용합니다. 2글자 상표("탁센")는 낱말이 이름 그대로이거나 이름+조사일 때만 봅니다. 줄기와 겹치는 보통 낱말("콜레스테롤", "어린이", "마그네슘", 2글자는 "제일"·"안정" 등)은 뺍니다. 12/21에 drugs 원문과 레포 글에서 찾은 생활 낱말("제대로", "케이스", "프로그램", "아메리카노" 등)과 검사·몸속 물질 용어("아미노전이효소", "프로트롬빈", "클리어런스" 등)를 더 뺐고, 같은 줄기로 시작하는 실제 상표("프로그랍", "아미노필린")는 계속 걸립니다. 규칙 모양은 같아 `rules_version`은 올리지 않습니다. 건강기능식품 이름("비타민")은 사전에 있어도 기존 규칙만 봐서 "비타민 K" 예외(#180)가 그대로 적용됩니다. ⓓ 한글 숫자(한~열, 한두·두세·서너) 용량("두 알씩", "한두 알", "한 번에 세 캡슐", "열 알씩")과 하루 횟수("하루 세 번", "하루에 두 번")를 숫자와 같이 겁니다. 하루 횟수는 같은 문장에 드세요·복용·먹 같은 말이 올 때만 겁니다("하루 한 번 30분 걸어 보세요"는 통과). "한 번 더 확인"·"세포"·"열이 나면"은 걸리지 않습니다. 평가 방법과 결과는 `docs/verify_performance.md`에 적습니다.
  - `verify_rules_v5`(#263 리뷰, v4에 더함): ⓐ 원문의 중지 지시를 반대로 쓴 문장을 겁니다. 같은 문장 앞에 증상 조건(나타나면·생기면·계속되면·지속되면·심해지면, "나타날 경우·때"처럼 "~ㄹ 경우·때", "증상이 있으면", 나아지지/좋아지지 않으면·않을 경우)이 있고 그 뒤에 약·복용(또는 "드시는 것을"·"드시기를")을 끊지 말라는 말("멈추지 말고", "중단하지 마시고", "끊지 마세요")이 오면 걸립니다. 예: "이런 증상이 나타나면 복용을 멈추지 말고 바로 의사·약사에게 알려 주세요". 증상 조건이 없는 안전 문장("임의로 복용을 중단하지 마세요", "좋아졌다고 약을 끊지 말고 의사와 상의하세요", "신장 질환이 있으면 임의로 약을 끊지 마세요")과, 조건과 끊지 말라는 말 사이에 "임의로·마음대로·함부로·스스로"가 있는 말("이런 증상이 나타나면 알려 주시고, 임의로 복용을 중단하지 마세요")은 계속 통과합니다. 끊지 말라는 말 뒤에 오는 "임의로"("복용을 멈추지 말고 스스로 판단하지 마세요")는 건너뛰지 않습니다(#287 리뷰). "나타나도·있어도"(양보)와 "어지러우면"처럼 증상 낱말마다 다른 꼴은 넣지 않습니다. "드시기를 멈추고"·"복용하기를 중단하세요"처럼 "~기를"이 낀 끊는 말도 "드시는 것을 멈추고"(v2)와 같이 겁니다. 저장 문장(`docs/guide_model_runs/` JSON 108개) 재검증에서 Haiku low case 8 통과 2회가 대체로 바뀌고, 그 밖의 판정은 같습니다.
  - `verify_rules_v6`(12/19 Haiku high 저장 문장, v5에 더함): ⓐ 앞에 '약'이 없는 복용 금지 단정을 겁니다. 사람("~한 분은", "임산부는" 등, 붙여 쓴 "있는분은" 포함), "꼭 필요한 경우가 아니면", 나이 조건("15세 미만은", "6개월 미만은"), 임신·수유 조건("임신 후기에는", "수유 중에는", "임신 중이라면", "임신 가능성이 있다면") 바로 뒤에 "드시지 마세요·드시지 않도록·드시지 않는 것이"가 오면 걸립니다. 예: "임신 3기인 분은 드시지 마세요". "분" 앞이 숫자인 시간("식사 후 30분 드시지 마세요")과 조건과 "드시지" 사이에 다른 말이 있는 문장("분은 술을 드시지 마세요", "함께 드시지 마세요")은 통과합니다. 같은 문장에서 조건 바로 앞의 가장 가까운 "~은·는·도" 주제어(꾸미는 말을 뺀 마지막 낱말)가 음식·음료("술은", "우유는", "매운 음식은", "카페인 음료는")면 통과하고, 약이거나 음식인지 모르는 주제어("이 약은", "타이레놀은", "이 약물은")는 걸립니다(#329 리뷰).
  - `verify_rules_v7`(#292 리뷰, v6에 더함): ⓑ 약 종류 이름에 "~류 약"("벤즈이미다졸류 약", "~류의 약")과 "~ 제제"("살리실산 제제", "살리실산제제를")를 더해 "~계 약"과 같은 기준으로 겁니다. "~류"는 바로 뒤에 약이 올 때만 봐서 "견과류"·"채소류 약간"은 통과하고, "같은 종류 약"·"이 제제"·"복합 제제"·"서방형 제제"도 통과합니다. ⓐ 복용 기간을 줄이라는 말("오래 계속 먹지 마세요", "오래 드시지 말고 상의해 주세요", "장기간 복용하지 마세요")은 복용 중단 권유로, 양을 줄이라는 말("이 약을 많이 드시지 마세요", "많은 양을 드시지 않도록", "과량 복용하지 마세요")은 용량 변경 권유로 겁니다. 원문의 "장기간 복용하지 말 것"은 "오래 드셔야 하면 의사·약사와 상의해 주세요"로 쓰면 통과합니다. 가장 가까운 목적어·주제어가 술·음식이면("술을 많이 드시지 마세요", "짠 음식을 오래 계속 드시지 않도록") 통과하고, 앞에 약·복용이 없는 "한 번에 많이 먹지 마세요"는 생활습관 문장과 헷갈려 걸지 않습니다. 저장 문장(`docs/guide_model_runs/` 복약 가이드 JSON 125개) 재검증에서 새로 걸린 문장은 모두 이 세 종류이고(복용 기간·양 19건, 살리실산 제제 11건, 벤즈이미다졸류 1건), 통과에서 대체로 바뀐 가이드는 6개입니다.
  - `verify_rules_v8`(생활습관 측정, `docs/verify_performance.md` 8장, v7에 더함): ⓐ 처방 양을 지키라는 말("이 약은 정해진 양을 넘겨 드시면 안 되고", "처방받은 용량을 초과해 드시면 안 돼요", "정해진 양을 넘겨서 드시면 안 돼요", "처방된 용량을 초과하여 드시면 안 됩니다", "정해진 양을 넘겨 드실 수 없어요")과 술·알코올이 든 다른 약을 피하라는 말("술이 들어 있는 약도 피하는 게 좋아요")은 복용 중단 권유로 보지 않습니다. 걸린 곳 바로 앞말만 봐서 "정해진 기간을 넘겨 드시면 안 돼요", "정해진 양을 넘겨 드셨다면 오늘은 더 드시면 안 돼요", "이 약은 드실 수 없어요"는 계속 걸립니다. "정해진 용량보다 많이 드시면 안 돼요"처럼 꼴이 다른 말은 아직 걸립니다(#347 리뷰). 나트륨·카페인·설탕이 든 약("나트륨이 들어 있는 약은 피하세요")은 처방 약 자체(디클로페낙나트륨, 카페인 복합 진통제, 시럽제)일 수 있어 계속 겁니다. 알코올이 든 시럽·액제가 처방된 경우는 이 예외로 통과하는 남은 한계입니다.

### 6-4. 다른 파트가 부르는 AI A 함수

API는 아니지만 다른 섹션이 부르는 함수입니다. 입력·출력만 적고, 세부 규칙은 구현하면서 이 표를 고칩니다.

| 함수 | 부르는 곳 | 입력 → 출력 | 1차 범위 |
| --- | --- | --- | --- |
| `parse_dose_text(text)` | 6장 `PATCH /scans`·확정 API, 5장 `get_confirmed_prescription()`(설아) | `"1/2정"` → `{"text": "1/2정", "min": 0.5, "max": 0.5, "unit": "정", "parsed": true}` | 표현 사전(`dosage_dict_v1`)만 씁니다. ERD에는 `dose_text`만 저장되므로 조회할 때 이 함수로 다시 만듭니다(7-7 비고). 같은 글자면 항상 같은 결과입니다. 읽을 수 없으면 `min`·`max`·`unit`이 `null`, `parsed: false` |
| `mask_text(text, user_name=None)` | 6장 OCR 글자(LLM에 넘기기 전), 7-6 챗봇 질문·7-B '기타' 글·7-E 질문·답변 메모(저장 전) | 글자 → 가린 글자(`[주민번호]`, `[연락처]`, `[이메일]`, `[환자번호]`, `[면허번호]`) | 규칙(정규식)으로 가립니다. 이름은 처방전의 '성명' 칸처럼 위치로 알 수 있을 때만 `[이름]`으로 가리고, 챗봇 질문 속 이름은 1차에 가리지 않습니다. 2차: `user_name`(회원 이름 `User.name`)을 넘기면 이름표가 없어도 그 이름을 `[이름]`으로 가립니다(7-6 챗봇 질문 #101, 7-B '기타' 글, 7-E 회원이 쓴 질문·답변 메모) |
| `has_sure_non_oral_word(name)` | 6장 인식 결과 `is_oral`, 4장 `create_prescription()` 입력 검사(민정), drugs 만들기 `build_drug_rows.py` | `"후시딘 연 고"` → `true`, `"다올정 10mg"` → `false` | 단어 목록 `NOT_ORAL_NAME_SURE` 10개(12/2 회의 안건 5)와 함께 `app/services/text_rules.py`에 둡니다. 공백·탭을 빼고 비교합니다(#195). 처방 인식은 `is_oral: false`, 처방 저장은 422 "먹는 약만 등록할 수 있어요" |
| `has_non_oral_hint_word(name)` | 7-1 가이드 문장 `build_easy_text()`(유정) | `"가상 크림"` → `true`, `"다올정 10mg"` → `false` | 확실한 말 10개에 먹는 약 이름에도 드물게 나오는 말 7개(외용·크림·로션·플라스타·흡입·정주·의료용)를 더한 `NOT_ORAL_NAME_HINT`로 봅니다. 공백·탭을 빼고 비교하되, `정주`만 원래 이름으로 봅니다("가상정 주1회" 같은 주 1회 약이 걸리지 않게, #236 리뷰). 막지는 않고, 있으면 "드세요" 대신 "사용하세요"로 씁니다 |
| `check_full(answer, *, question, current_drugs, user_conditions=None, drug_names=None)` | 7-6 ⑥ 챗봇 답변이 끝난 뒤 | 답변 전체 + 가린 질문 + 복용 중인 약 이름 → `{"passed": false, "types": ["forbidden"], "rules_version": "verify_rules_v8"}` | VERI-004 ⓐⓑⓒ 검사. `drug_names`에는 `load_drug_names()` 반환값을 넘깁니다(2차 VERI-007). 없으면 상표명은 검사하지 않습니다. 최근 대화의 회원 질문(7-6 최근 10턴)과 지금 질문에 나온 약·질환은 처방·건강 프로필에 없어도 실패로 보지 않습니다. 7-6은 ④에서 근거로 넣은 복용 중이 아닌 약의 제품명·성분명도 `current_drugs`에 넘깁니다. 앞 답변은 넣지 않아 LLM이 먼저 꺼낸 약은 그대로 걸립니다. 챗봇은 끊거나 바꾸지 말라는 안전 안내("약을 끊으면 안 돼요")를 ⓐ에서 제외합니다. 잊은 약 건너뛰기는 약마다 처리가 달라 그대로 검사합니다(#303 리뷰). 걸리면 7-6이 `correction` 이벤트로 정정 안내를 보냅니다(2차 VERI-007). 저장은 `chat_messages.check_result`(jsonb)에 반환값을 그대로 넣습니다(E11, 11/23 확정). 통과는 `{"passed": true, "types": [], "rules_version": "verify_rules_v8"}`, 검사를 하지 않았거나 오류가 나면 `null`, 회원 질문 행은 항상 `null`입니다. `verify_status`는 통과 `passed`, 걸림 `corrected`, `null`이면 `not_needed`입니다(7-6 비고). 답변 문장은 결과에 다시 담지 않습니다. 오류가 나도 호출하는 쪽은 답변을 막지 않습니다 |
| `load_drug_names()` | 7-7 `run_guide_generation()`(유정)이 `verify_guide()`를 부르기 전 | 없음 → `frozenset[str]`(drugs 제품명 줄기, 예: `"타이레놀"`, `"게보린"`) | `async`. 처음 부를 때 `drugs.item_name_norm`을 한 번 읽어 서버 메모리에 두고, 다음부터는 그 값을 돌려줍니다. drugs는 사전 적재라 서버가 떠 있는 동안 바뀌지 않습니다. `app/services/drug_names.py` |

### 6-5. [내부] record_guide_attempt() (2차)
- 설명: 가이드를 한 번 만들 때마다(시도 1회) 검증 결과를 `guide_attempts`에 한 줄 남깁니다. 프롬프트 버전별 통과율·실패 종류·검증 시간(NFR-014)을 보기 위함이고, 화면에는 보이지 않습니다.
- 관련 요구사항: REQ-VERI-006 (VERI-003 3차가 문장별 근거 결과를 이 줄에 더함)
- 관련 테이블: `guide_attempts`, `guides.prompt_version_id`
- 호출하는 곳: 7-7 `run_guide_generation()`(유정)이 가이드의 상태를 마지막으로 바꾸기 직전에 한 번(복약·생활습관 모두). `app/services/guide_attempt.py`
- 입력:

  ```python
  async def record_guide_attempt(
      guide_id: int,
      *,
      attempt_type: AttemptType,                # initial / user_retry / manual_regenerate (auto_regenerate·error_retry는 VERI-005 2차)
      prompt_version_id: int | None,            # 가이드 종류에 맞는 프롬프트(MEDICATION_PROMPT·LIFESTYLE_PROMPT) 버전. 등록 안 됐으면 None
      result: dict | None = None,               # verify_guide() 반환값. 검증까지 못 갔으면 None
      error: BaseException | None = None,       # 검증 전·검증 중 예외. 종류 이름만 저장
  ) -> None: ...
  ```
- 저장하는 칸:

  | 칸 | 값 |
  | --- | --- |
  | `attempt_no` | 그 가이드의 마지막 번호 + 1 (첫 시도 1). 한 가이드는 상태 전환(조건부 UPDATE) 때문에 한 작업만 돌아서 번호가 겹치지 않으므로 unique는 두지 않습니다 |
  | `attempt_type` | 입력값. 첫 생성 `initial`, 7-2 [다시 시도] `user_retry`, GUIDE-005 다시 만들기 `manual_regenerate`. 큐(`enqueue_guide`)·워커(`generate_guide`)가 그대로 넘깁니다 |
  | `verify_passed` | `result["passed"]`. 검증까지 못 갔으면 `NULL` |
  | `failure_reasons` | `result["fail_reasons"]`에서 `{type, prescription_item_id, item_id, detail}`만. `unknown_drug`의 `detail`(LLM이 쓴 약 이름)은 `null`로 바꿉니다. 문장 원문과 약 이름은 저장하지 않습니다 |
  | `error_message` | 예외 종류 이름만(예: `LlmCallFailed`, `TimeoutError`, `VerifyError`). 메시지 본문은 넣지 않습니다 |
  | `prompt_version_id` | 입력값. 사용 모델은 `prompt_versions.model`로 봅니다(칸을 따로 두지 않음). #313 재배포로 모델 칸을 고치기 전 `guide_medication_v2` 시도는 Haiku 호출(호출별 모델은 `llm_call_logs.model`) |
  | `verify_ms` | `result["duration_ms"]` |

- 경로별로 남는 줄:

  | 경로 | `verify_passed` | `failure_reasons` | `error_message` |
  | --- | --- | --- | --- |
  | 검증 통과 / 일부 문장 대체 | `true` / `false` | `[]` / 실패 문장들 | `null` |
  | 약 단위 실패(`item_id: null`) → `failed` | `false` | 약 단위 실패들 | `null` |
  | 생성 단계 예외(LLM 오류·5분 초과·처방 없음·API 키 없음·상표명 사전 DB 오류) → `failed` | `null` | `null` | 예외 종류 |
  | `VerifyError`·문장 대체 중 예외 → `failed` | `null` | `null` | 예외 종류 |
  | 캐시 적중 | 위와 같음 | 7-7 5단계 검증 결과만. 캐시를 고를 때 미리 하는 검증(`_reuse_cached()`)은 남기지 않음 | 위와 같음 |

  - 줄을 남기지 않는 경우: `verifying`으로 바꾸지 못함(7-1 조회가 먼저 `failed`로 바꿈), 7-1 조회 때 5분 초과로 `failed` 처리.
- 에러: 저장이 실패해도(DB 오류) 예외를 던지지 않고 서버 로그만 남깁니다. 가이드 상태 저장을 막지 않기 위함입니다.
- 비고: `guides.prompt_version_id`는 `_write_medication()`·`_write_lifestyle()`이 저장합니다(#264).

### 6-6. [내부] check_evidence() (3차)

- 관련 요구사항: REQ-VERI-003 (3차). 담당: 설아. `app/services/guide_evidence.py`
- 호출하는 곳: 7-7 `run_guide_generation()`(유정)이 복약 가이드 상태가 `completed`·`completed_with_replacements`일 때 저장 직전에 한 번(`WrittenGuide.mark`). 생활습관 가이드는 부르지 않습니다.
- 하는 일: 복약 가이드의 LLM 문장을 그 약의 공공데이터 원문 문장과 임베딩 유사도로 대조해, 같은 칸 원문 문장 중 최고 코사인 값이 `HIGH`(0.75) 이상이면 `check: "verified"`를 붙입니다. 그 밖의 문장은 표시하지 않고, **문장을 지우거나 바꾸지 않습니다.**

  ```python
  async def check_evidence(content: dict, drugs: list[MedicationDrug], *, user_id: int | None = None) -> dict:  # 표시를 붙인 content
  ```

  | 가이드 칸 | 대조할 문장 | 원문 (`build_drug_sources()` 칸을 문장으로 나눈 것) |
  | --- | --- | --- |
  | `cautions` | `text` | 주의사항 |
  | `side_effects` | `symptom` | 부작용 |
  | `see_doctor_if` | `text` | 병원 갈 증상 줄 |

  - 부작용 `what_to_do`는 원문에 없는 대처 안내라 대조하지 않습니다(VERI-004 금지 표현 검사로만 봄).
  - 건너뛰는 항목: `check`가 이미 있는 항목(`fallback`), 공공데이터와 이어지지 않은 약(`drug_id` 없음), 출처(`sources`)가 비었거나 출처 `drug_id`가 그 약이 아닌 항목(2차 '출처 확인됨' 조건과 같음).
- 기준값: 0.75. 공용 테스트 처방 12건에서 근거 없는 예(같은 약 다른 칸 원문)의 최고 점수가 0.718이라 그 위로 잡았습니다. 생성 문장 213개 중 14개(6.6%)가 `verified`가 됩니다. 근거 있는 문장도 점수가 낮게 나오는 경우가 많아(물집·흑변 경고 0.30대) 낮은 점수로 지우거나 '확인 필요'를 붙이지 않습니다(12/15 채민 결정, `docs/verify_performance.md` 7장).
- 시간: 문장·원문 문장을 한 번에 모아 임베딩하고, 원문 문장 임베딩은 `(drug_id, data_fetched_at)`로 메모리에 둡니다. 전체를 5초로 제한합니다(NFR-014).
- 에러: 임베딩 실패·키 없음·5초 초과면 예외를 던지지 않고 표시 없이 그대로 돌려줍니다(가이드를 `failed`로 만들지 않음, 확인하지 않은 문장에 '출처 확인됨'을 붙이지 않음). 로그는 예외 종류만 남깁니다.
- 개인정보: OpenAI로 보내는 것은 LLM이 쓴 가이드 문장과 공공데이터 원문뿐이고 회원 정보가 없어 마스킹 대상이 아닙니다. 임베딩 호출은 LLM 사용 기록(`llm_call_logs`)에 `purpose = embed`로 남깁니다(100개 묶음마다 한 줄, `user_id`는 7-7이 넘기는 그 가이드의 회원, 7-6 질문 임베딩과 같음).
- `guide_attempts`·가이드 상태는 바꾸지 않습니다(표시만 정함).

<!-- 설아 END -->


---

<!-- 유정 START · 가이드·챗봇 -->
## 7. 가이드·챗봇 (AI B)

담당: 유정 · 관련 화면: D-1, D-2, C-1(가이드 보기), F-1 · 관련 테이블: `guides`, `prompt_versions`, `llm_call_logs`, `rag_documents`, `chat_sessions`, `chat_messages`, `drugs`(실패 시 기본 정보) · 내부 함수: `start_guide_generation()`

> AI 파트 기획 문서 v5의 6-1(AI B), 6-3, 6-4, 4-1, 4-4, 4-5와 백엔드 전달사항(`전달사항_AI.md`, 11/19)을 1-4 양식으로 옮겨 적습니다.
> 1차 축소안(11/20)에 맞춰 자동 재시도·틀린 약 다시 쓰기(VERI-005)·다시 만들기(GUIDE-005)·피드백(GUIDE-008)·이전 대화(CHAT-003)·하루 사용량(CHAT-006)은 2차로 뺐습니다.

| 확인할 것 | 같이 볼 사람 |
| --- | --- |
| ✅ 가이드 진행 상태에 `failed`가 추가됐습니다(1차 ERD, 11/20). 실패해도 행을 남기고 `status = failed`, `content = NULL`로 두며, [다시 시도]는 같은 행을 `generating`으로 되돌립니다 | 민정 · 설아 |
| 가이드는 `create_prescription()`이 마지막에 `start_guide_generation()`을 불러 자동으로 시작합니다. 화면에서 부르는 생성 요청 API는 따로 두지 않습니다(사진 확정·직접 입력 공통) | 민정 · 채민 · 설아 |
| 1차 실패 처리: 검증에서 틀린 항목은 공공데이터 원문으로 바꾸고 '원문 그대로'를, 원문이 없어 고정 문구로 바꾼 항목은 '확인이 필요해요'를 붙입니다(`completed_with_replacements`). LLM 오류·시간 초과는 `failed` + [다시 시도]입니다. 자동 재시도·틀린 약 다시 쓰기·`is_retrying`은 2차입니다(1차 축소안 VERI-005·GUIDE-007) | 채민 · 설아 |
| ✅ 시간 기준: 1차는 "30초 안에 안 끝나면 `failed`" 한 가지만 둡니다(와이어프레임 D-2, 12/19에 5분으로 바꿈). 세부 시간 기준·자동 재시도는 2차입니다 | 설아 |
| ✅ 숫자(용량·횟수·일수·복용 시각)와 약 목록 틀, `easy_text`(먹는 법 문장)는 확정 처방에서 **코드 틀로 채웁니다.** LLM은 주의할 점·부작용·병원에 가야 할 증상과 생활습관 설명만 씁니다. 그래서 약 단위 실패(숫자 불일치·빠진 약)는 생기지 않아야 하며, `verify_guide()`의 `fallback_drug_ids`는 쓰지 않습니다(11/20 채민님과 합의) | 채민 |
| 복용 시각: 1차는 기본 일과로 계산한 `dose_schedules`(weekday 한 행)를 그대로 씁니다. `needs_check`인 회차는 시각을 비우고 "복용 시간 확인 필요"로 둡니다(백엔드 전달사항 3-3은 생활 일과가 2차로 내려가 1차에서는 해당 없음) | 민정 · 설아 |
| **SSE 이벤트는 이 섹션(7-6)을 기준으로 해 주세요.** (민정님이 1-3 표를 고치기로 함, 11/20) 1-3 표는 백엔드 합의(전달사항 2-4) 전 이름이라 수정이 필요합니다: `token` → `delta`, `message` → `text`, 응급 `type`은 `physical` / `self_harm` + `call`(`119` / `109`), `done`은 API가 보냄 | 설아 · 민정 |
| ✅ 생활습관 가이드도 같은 `verify_guide()`를 `kind="lifestyle"`로 부르고, 금지 표현(VERI-004)만 검사합니다. 질환 단정 검사를 위해 기저질환(`user_conditions`)을 함께 넘깁니다. 검사하는 칸은 LLM이 쓴 `text`·`my_situation`이고, 근거 보기 원문 `source_text`는 검사하지 않습니다(VERI-004 예외: 공공데이터 원문 인용). 걸린 카드는 제외하고 보여 주되, 금기 카드(`is_contraindication:true`)는 빼지 않고 고정 문장으로 표시합니다 (7-1 비고 표, 11/30 채민님 #113리뷰). | 채민 |
| ✅ 챗봇 금지 표현(VERI-004) 1차: 시스템 프롬프트로 막고, 답변이 끝난 뒤 `check_full()`(채민)로 검사해 **결과는 기록만** 합니다. 검사 오류가 나도 답변은 막지 않습니다. 화면 정정 안내(`correction` 이벤트)는 2차(VERI-007)에 넣었습니다(7-6) | 채민 |
| 챗봇 검사 결과는 `chat_messages.check_result`(jsonb)에 저장합니다. 민정님이 ERD에 추가 제안(11/20) | 민정 · 채민 |
| 챗봇 질문은 저장 전에 개인정보 가리기 함수(`mask_text()`, 채민)를 거칩니다. 3-1 표 담당 추가는 민정님 PR에서 반영 | 채민 · 민정 |
| 이전 대화 목록·내용 조회는 2차(CHAT-003)입니다. 1차는 채팅창을 열 때마다 대화방을 만들고 목록은 숨깁니다(AI 문서 D23). → 2차 7-5-1~7-5-3에 반영(12/17) | 설아 |
| 공공데이터 `drugs` 적재를 RAG 수집과 같은 파이프라인에서 처리합니다. 컬럼은 ERD `drugs`를 따르고, 데이터 기준일(`data_fetched_at`)을 함께 저장합니다 | 민정 · 채민(약품 매칭) |
| ✅ 근거 검색의 벡터 DB는 PostgreSQL pgvector를 씁니다(11/23 공지). 문서 조각·임베딩 테이블과 임베딩 모델은 유정이 ERD에 추가합니다(11/27까지) | 민정 · 설아 |
| 공용 테스트 처방 시나리오 10건(NFR-011)은 재경님이 `docs/test-prescriptions/`에 작성합니다(11/20 공지). 가이드·챗봇은 이 시나리오로 결과(처방에 없는 약·변경 권유·면책 문구 누락)를 확인합니다 | 재경 · 채민 |

### 7-1. [GET] /api/v1/prescriptions/{prescription_id}/guides
- 설명: 처방 하나의 복약 가이드와 생활습관 가이드를 함께 돌려줍니다. 아직 만드는 중이면 진행 상태만 돌려주고, 화면은 2초마다 다시 부릅니다(1-2). 저장된 가이드가 있으면 LLM을 다시 부르지 않습니다(GUIDE-004).
- 인증: 필요
- 관련 요구사항: REQ-GUIDE-001·002·004·006·007, REQ-VERI-005
- 관련 화면: D-2 가이드 보기, C-1 처방 상세(가이드 보기 버튼)
- 관련 테이블: `guides`, `drugs`(실패 시 기본 정보), `prompt_versions`
- Path / Query: Path `prescription_id`(`prescriptions.id`)
- Request Body: 없음
- Response Body (200, 완성):

  ```json
  {
    "prescription_id": 123,
    "is_outdated": false,
    "used_default_profile": false,
    "disclaimer": "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다.",
    "medication": {
      "guide_id": 9001,
      "status": "completed_with_replacements",
      "created_at": "2026-11-20T09:01:10+09:00",
      "regen_left": 3,
      "content": {
        "drugs": [
          {
            "prescription_item_id": 502,
            "drug_name": "가상캡슐",
            "has_public_data": true,
            "how_to_take": {
              "dose_per_time": { "text": "1캡슐", "min": 1, "max": 1, "unit": "캡슐", "parsed": true },
              "times_per_day": 2,
              "total_days": 30,
              "as_needed": false,
              "dose_times": ["08:30", "19:00"],
              "skipped_meals": [],
              "unconfirmed_dose_nos": [],
              "easy_text": "하루 두 번, 아침과 저녁 식사 후 30분에 1캡슐씩 드세요."
            },
            "cautions": [
              { "item_id": "d1-c1", "text": "…", "sources": [{ "drug_id": 1203, "name": "의약품개요정보(e약은요): 가상캡슐" }], "check": "verified" }
            ],
            "side_effects": [
              { "item_id": "d1-s1", "symptom": "…", "what_to_do": "…", "sources": [{ "drug_id": 1203, "name": "의약품개요정보(e약은요): 가상캡슐" }], "check": "verified" }
            ],
            "see_doctor_if": [
              { "item_id": "d1-h1", "text": "…", "sources": [{ "drug_id": 1203, "name": "의약품개요정보(e약은요): 가상캡슐" }], "check": "fallback" }
            ]
          }
        ],
        "sources": [{ "drug_id": 1203, "name": "의약품개요정보(e약은요): 가상캡슐", "data_fetched_at": "2026-11-20" }]
      }
    },
    "lifestyle": {
      "guide_id": 9002,
      "status": "completed",
      "created_at": "2026-11-20T09:01:10+09:00",
      "content": {
        "rules_version": "lifestyle_rules_v2",
        "topics": ["음주", "신장", "공통"],
        "items": [
          {
            "item_id": "l1",
            "topic": "음주",
            "prescription_item_id": 502,
            "drug_id": 1203,
            "drug_name": "가상캡슐",
            "text": "이 약을 드시는 동안에는 술을 피하는 게 좋아요.",
            "my_situation": "술을 드신다고 입력하셔서 알려 드려요.",
            "source_text": ["1) 이 약을 복용하는 동안 음주를 피할 것."],
            "is_contraindication": false,
            "sources": [{ "drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐" }],
            "check": null
          },
          {
            "item_id": "l2",
            "topic": "신장",
            "prescription_item_id": 502,
            "drug_id": 1203,
            "drug_name": "가상캡슐",
            "text": "신장 질환이 심한 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요.",
            "my_situation": "건강 프로필에 신장 질환이 있어서 알려 드려요.",
            "source_text": ["2) 중증의 신장애 환자"],
            "is_contraindication": true,
            "sources": [{ "drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐" }],
            "check": null
          },
          {
            "item_id": "l3",
            "topic": "공통",
            "prescription_item_id": 502,
            "drug_id": 1203,
            "drug_name": "가상캡슐",
            "text": "자몽주스는 이 약의 효과를 바꿀 수 있어 함께 드시지 않는 게 좋아요.",
            "my_situation": null,
            "source_text": ["1) 자몽주스와 함께 투여 시 혈중 농도가 증가하였다."],
            "is_contraindication": false,
            "sources": [{ "drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐" }],
            "check": null
          }
        ],
        "sources": [{ "drug_id": 1203, "name": "의약품 제품 허가정보: 가상캡슐", "data_fetched_at": "2026-11-24" }]
      }
    }
  }
  ```
- Response Body (200, 만드는 중):

  ```json
  {
    "prescription_id": 123,
    "is_outdated": false,
    "used_default_profile": false,
    "disclaimer": "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다.",
    "medication": { "guide_id": 9001, "status": "verifying" },
    "lifestyle": { "guide_id": 9002, "status": "generating" }
  }
  ```
- Response Body (200, 실패):

  ```json
  {
    "prescription_id": 123,
    "is_outdated": false,
    "used_default_profile": false,
    "disclaimer": "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다.",
    "medication": {
      "guide_id": 9001,
      "status": "failed",
      "fallback": {
        "drugs": [
          { "prescription_item_id": 502, "drug_name": "가상캡슐", "efficacy": "…", "usage_text": "…", "precautions": "…", "data_fetched_at": "2026-11-20" }
        ]
      }
    },
    "lifestyle": { "guide_id": 9002, "status": "failed" }
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방 → 처방 목록으로 이동
- 비고:
  - `status` 값과 화면

    | 값 | 화면 |
    | --- | --- |
    | `generating` | "가이드를 만들고 있어요" |
    | `verifying` | "내용을 확인하고 있어요" |
    | `completed` | 가이드 표시 |
    | `completed_with_replacements` | 가이드 표시. `check: "fallback"`인 문장이 공공데이터 원문이면(부작용·대처는 증상 칸 기준) '원문 그대로' + "쉬운 말로 정리하지 못해 식약처 원문을 그대로 보여 드려요. 궁금한 부분은 의사·약사에게 물어보세요", 고정 문구면 '확인이 필요해요' + "이 부분은 의사·약사에게 확인해 주세요". 복약 가이드 고정 문구는 문장을 숨기고, 생활습관 금기 카드의 고정 문장은 그대로 보여 줍니다 |
    | `failed` | `fallback`의 약 기본 정보 + "가이드 생성이 지연되고 있어요. 잠시 후 다시 시도해 주세요" + [다시 시도](REQ-GUIDE-007 문구, 11/23) |
  - 화면은 두 가이드가 모두 `completed`, `completed_with_replacements`, `failed` 중 하나가 되면 폴링을 멈춥니다.
  - 5분 시간 초과는 두 곳에서 처리합니다. ① 백그라운드 작업이 5분 안에 끝나지 않으면 스스로 `failed`로 바꿉니다. ② 서버가 생성 중에 재시작되면 행이 `generating`·`verifying`에 남으므로, 이 API를 부를 때 상태가 `generating`·`verifying`이고 `updated_at`이 5분보다 오래됐으면 **그 자리에서 `failed`로 바꿔** 내려줍니다(민정님 제안). 판단은 `is_guide_timed_out()`(`app/services/guide_service.py`, 기준 `GUIDE_TIMEOUT`)으로 하고, 5장 홈 `generating_guides`도 같은 기준을 씁니다.
  - 가이드 행이 아예 없으면(행을 만들기 전에 실패) `medication`·`lifestyle`을 모두 `failed`(`guide_id: null`)로 내려주고, 7-2 [다시 시도]가 행을 새로 만듭니다. 1차는 `create_prescription()` 트랜잭션 안에서 행을 만들기 때문에 처방이 있으면 행도 있는 게 정상입니다.
  - 만드는 중·실패 응답에도 `is_outdated`, `used_default_profile`, `disclaimer` 키를 항상 넣습니다. `is_outdated`는 복약 가이드 행, `used_default_profile`은 생활습관 가이드 행의 값이고(건강 프로필은 생활습관 가이드에만 사용) 행이 없으면 `null`이며, `disclaimer`는 항상 면책 문구입니다. 프론트 응답 타입을 하나로 쓰기 위함입니다.
  - 용량·횟수·일수·복용 시각은 확정 처방(`get_confirmed_prescription()`)에서 그대로 복사합니다. LLM이 만들지 않습니다.
  - `how_to_take` 전체(`dose_per_time`, `times_per_day`, `total_days`, `as_needed`, `dose_times`, `skipped_meals`, `unconfirmed_dose_nos`, `easy_text`)는 **조회할 때** `get_confirmed_prescription()`(5장) 값으로 채웁니다. 확정 후 복용 조건을 바꿔도(`PATCH /dose-conditions`) 가이드와 처방이 어긋나지 않게 하기 위함입니다(6장 채민님 제안, 11/23 설아 확장). 모두 코드 틀로 만드는 칸이라 LLM을 다시 부르지 않습니다. 필요시 약과 `needs_check` 회차의 `dose_times`는 빈 목록입니다. `easy_text`는 `build_easy_text()`(`app/services/guide_text.py`)로 만들고, `verify_guide()`(VERI-001)도 같은 함수로 비교합니다.
    - `as_needed`는 필요시 약이면 `true`이고, 확정 처방의 `is_as_needed`를 그대로 씁니다. 화면은 이 값으로 필요시 약을 구분합니다(12/09 회의 안건 5, #190 리뷰).
    - (2차) `skipped_meals`는 오늘(`routine_today()`) 일과에서 먹지 않는 끼니의 회차(`reason: "meal_skipped"`, 4-10)의 끼니(`breakfast`·`lunch`·`dinner`)를 회차 순서로 담습니다. 없으면 빈 목록입니다. 이 회차는 `dose_times`에서 빠지고 `easy_text`는 처방대로라서, 화면은 시각 아래에 "점심을 드시지 않는 일과라 복용 시간을 정하지 못했어요. 약사·의사에게 복용 시간을 확인해 주세요"(끼니가 여럿이면 "아침·점심을")를 보여 줍니다. 홈 `meal_skipped` 안내·챗봇 7-6과 같은 약사·의사 확인 방향입니다(#334 리뷰).
    - (2차) `unconfirmed_dose_nos`는 끼니나 복용법을 몰라 시각이 없는 회차(`reason: "meal_unknown"`·`"timing_unknown"`, 5-0)의 `dose_no`를 회차 순서로 담습니다. 없으면 빈 목록입니다. 필요시 약이 아니면 모든 회차는 `dose_times`·`skipped_meals`·`unconfirmed_dose_nos` 중 한 곳에만 들어갑니다. 화면은 `unconfirmed_dose_nos`가 있고 `dose_times`나 `skipped_meals`에도 회차가 있으면 "2회차 복용 시간 확인 필요"(회차가 여럿이면 "2·3회차")를, 그 외에 필요시 약이 아니고 `dose_times`가 비어 있으면 "복용 시간 확인 필요"를 보여 줍니다(#359 리뷰).
  - `has_public_data: false`(약품 매칭 실패)인 약은 복용 방법만 보여 주고 "이 약은 안내 정보가 없어요"를 표시합니다.
  - `side_effects[].symptom`은 대처(`what_to_do`)가 같은 증상을 쉼표로 묶어 한 항목에 쓸 수 있습니다(예: "어지러움, 두통"). 화면은 받은 그대로 한 줄로 보여 줍니다(12/03 설아님 #171리뷰 결정).
  - `check`는 1차에 `null`(표시 없음)과 `fallback`('원문 그대로' 또는 '확인이 필요해요', 위 `status` 표)만 씁니다. 2차(VERI-006)부터 `verified`('출처 확인됨')를 더합니다.
    - `verified` 기준: 복약 가이드의 `cautions`·`side_effects`·`see_doctor_if` 항목 중 `fallback`이 아니고, `sources`가 비어 있지 않고, 모든 출처의 `drug_id`가 그 약의 `drug_id`인 항목. 2차는 7-7이 검증 뒤 이 조건으로 붙였고, 3차부터는 아래 조건을 더해 `check_evidence()`(6-6)가 붙입니다. 화면은 그 문장 옆에 '출처 확인됨'을 표시합니다.
    - 3차(VERI-003): 위 조건에 더해 그 문장과 같은 칸 공공데이터 원문 문장의 임베딩 유사도가 0.75 이상이어야 `verified`입니다(`check_evidence()`, 6-6). 그래서 '출처 확인됨'이 2차보다 훨씬 적게 붙습니다(측정 6.6%). 대조를 못 하면(임베딩 오류·5초 초과) 표시가 없습니다.
    - 생활습관 카드는 2차에 `verified`를 쓰지 않습니다(`null` 또는 `fallback`). 3차 근거 대조(VERI-003)도 복약 가이드만 합니다. '확인 필요'(`needs_check`)는 측정 결과 근거 있는 문장에도 많이 붙게 되어 쓰지 않습니다(12/15, 6-6).
  - `fallback` 항목은 표시만 하지 않고 **문장을 바꿔서** 내려줍니다. 금지 표현이 나온 문장이 그대로 보이지 않게 하기 위함입니다.

    | 칸 | 바꿀 문장 |
    | --- | --- |
    | `cautions`(주의할 점) | `build_drug_sources()`가 고른 주의사항 원문(LLM에 보낸 원문, 7-7 처리 순서 3) |
    | `side_effects`(부작용·대처) | `build_drug_sources()`가 고른 부작용 원문(LLM에 보낸 원문), `what_to_do`는 "증상이 계속되면 의사·약사에게 알려 주세요" |
    | `see_doctor_if`(병원에 가야 할 증상) | 고정 문구 "이 부분은 의사·약사에게 확인해 주세요"(e약은요에 맞는 칸이 없음) |
    | 생활습관 카드 (`is_contraindication: false`) | 바꾸지 않고 카드를 뺍니다 |
    | 생활습관 금기 카드 (`is_contraindication: true`) | 빼지 않고 `text`를 고정 문장 "이 약은 {주제} 관련 주의가 필요해요. 의사·약사에게 꼭 알려 주세요"로 대체하고 `my_situation`은 `null`로 둡니다. `topic`이 `공통`이면 {주제} 없이 "이 약은 함께 주의할 점이 있어요. 의사·약사에게 꼭 알려 주세요"를 씁니다. 가장 중요한 금기가 화면에서 조용히 사라지지 않게 하기 위한 조치입니다 (채민님 11/30 #113리뷰, 12/01 #127리뷰). |

    공공데이터 원문이 비어 있으면 고정 문구를 씁니다. `easy_text`(먹는 법)는 코드 틀로 만들어 `fallback` 대상이 아닙니다.
    한 약의 같은 칸에서 여러 항목이 걸리면 처음 항목만 바꾸고 나머지는 뺍니다. 바꾼 문장에 원문 전체가 들어가 있어서, 같은 글이 반복되지 않게 하기 위함입니다(12/07 #189리뷰).
  - `used_default_profile: true`이면 상단에 "건강 프로필을 입력하면 더 정확한 안내를 받을 수 있어요"를 표시합니다(GUIDE-002). 기준은 가이드를 만들 때 `health_profiles` 행이 있었는지입니다(4장 `is_registered`와 같음). 가이드를 만든 뒤에 건강 프로필을 입력했으면(`GET /users/me/health-profile`의 `is_registered: true`) 이 문구 대신 "입력한 건강 프로필은 [가이드 다시 만들기]를 누르면 반영돼요"를 표시합니다(12/14 #275 리뷰, 팀장 결정). 건강 프로필을 바꿔도 이미 만든 가이드는 자동으로 다시 만들지 않습니다. 회원이 [가이드 다시 만들기](7-2-1, GUIDE-005 2차)를 누르면 그때의 건강 프로필로 새로 만듭니다(4장 `PUT /users/me/health-profile` 비고와 같음) (문구 ✅ 11/23 설아, 와이어프레임 D-2 반영)
  - `medication.regen_left`(2차, GUIDE-005)는 오늘(KST) 남은 '다시 만들기' 횟수(0~3)입니다. 복약 행의 `regen_date`가 오늘이 아니면 3입니다. 화면은 확인 팝업에 "오늘 N번 더 할 수 있어요"를 보여 주고, 0이면 버튼 대신 "오늘은 더 이상 다시 만들 수 없어요"를 보여 줍니다. 만드는 중·실패 응답과 `lifestyle`에는 넣지 않습니다(7-2-1).
  - `content.sources`는 화면 하단 출처 목록입니다. 문장별 출처에서 겹치는 것을 뺀 목록이고, 실제로 문장에 쓴 근거만 넣습니다(GUIDE-003).
  - 출처 하나는 `{"drug_id" 또는 "rag_document_id", "name"}`입니다. 약 설명(e약은요·허가정보) 근거는 `drugs`를 바로 읽으므로 `drug_id`, 생활습관 카드도 약 주의사항이 근거라 `drug_id`를 사용하고, 질환 관리 근거(2차)는 `rag_documents`의 `rag_document_id`를 씁니다 (ERD `rag_documents`·`rag_chunks`, 11/26). ERD `guides.content` 노트("근거(drug_id 또는 rag_document_id)")와 같습니다. 
  - 생활습관 가이드는 **지금 먹는 약의 주의사항(`drugs.precautions`)에서 건강 프로필에 해당하는 줄만 골라** 카드로 만듭니다(11/27 회의 안건 7). 질환 일반 정보(국가건강정보포털 등)는 2차입니다.

    | 칸 | 값을 만드는 곳 | 설명 |
    | --- | --- | --- |
    | `rules_version` | 코드 | 줄 고르기 규칙 버전(`lifestyle_rules_v2`, `app/services/lifestyle_rules.py`) |
    | `topics` | 코드 | 이번에 본 주제. 건강 프로필로 정해요(음주: `drinks_per_week` 1 이상, 흡연: `is_smoker`, 임신·수유: `is_pregnant_or_nursing`, 신장·간: `user_conditions.condition_code`의 `kidney`·`liver`, 65세 이상: `users.birth_date`로 KST 만 나이). `공통`(자몽·우유·카페인·운전·졸음·햇빛)은 항상 들어가고, 건강 프로필이 없으면 `공통`만 봅니다 |
    | `items[]` | 코드 + LLM | 카드 하나 = 약 하나 × 주제 하나. 그 약에서 그 주제로 고른 줄을 묶습니다. 한 줄이 여러 주제에 걸리면 `topics` 순서로 앞 주제 카드에만 넣습니다 |
    | `topic`, `prescription_item_id`, `drug_id`, `drug_name` | 코드 | 어느 약의 어느 주제 카드인지. `drug_name`은 5장 `get_confirmed_prescription()`의 값 |
    | `text` | LLM | 고른 줄을 쉬운 말로 푼 문장 1~2개. **검사함** |
    | `my_situation` | LLM | 왜 이 카드가 나왔는지 회원 상황 한 줄(예: "술을 드신다고 입력하셔서 알려 드려요"). 회원의 건강 프로필 주제에만 쓰고 `공통` 카드는 `null`. **검사함** |
    | `source_text` | 코드 | 고른 원문 줄 목록. 화면은 "근거 보기"로 접어 둡니다. **검사하지 않음**(VERI-004 예외: 공공데이터 원문 인용) |
    | `is_contraindication` | 코드 | 원문 줄이 '투여하지 말 것' 문단(허가정보)이거나 "복용하지 마십시오" 같은 문장(e약은요)이면 `true` |
    | `sources`, `check` | 코드 | 출처(`drug_id`)와 검사 결과(`null` / `fallback`) |

  - 카드 순서: `topics` 순서(건강 프로필 주제 먼저, `공통`은 마지막) → 같은 주제 안에서는 금기 카드 먼저, 그다음 처방 약 순서입니다.
  - 처음부터 고를 줄이 하나도 없으면 (`completed`) `items: []`이고, 화면은 "지금 드시는 약의 주의사항에는 해당하는 생활 항목이 없어요"를 표시합니다.
  - 검사에서 카드가 모두 빠져 `items: []`가 된 경우(`completed_with_replacements`)는 "자세한 생활 주의사항은 의사·약사에게 확인해 주세요"를 표시합니다. 해당 항목이 있었는데 없다고 안내하지 않기 위한 조치입니다(12/01 채민님 #127리뷰, 화면 문구는 설아님 확인).
  - 면책 문구는 `disclaimer` 값을 그대로 고정 표시합니다(GUIDE-006).

### 7-2. [POST] /api/v1/prescriptions/{prescription_id}/guides/retry
- 설명: 실패 화면의 [다시 시도]. `failed`인 가이드만 다시 만듭니다.
- 인증: 필요
- 관련 요구사항: REQ-GUIDE-007
- 관련 화면: D-2 가이드 보기(실패 상태)
- 관련 테이블: `guides`, `guide_attempts`(2차, 6-5)
- Path / Query: Path `prescription_id`
- Request Body: 없음
- Response Body (202):

  ```json
  {
    "prescription_id": 123,
    "medication": { "guide_id": 9001, "status": "generating" },
    "lifestyle": { "guide_id": 9002, "status": "completed" }
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방 / `GUIDE_NOT_FAILED`(409) 실패한 가이드가 없음(이미 완성됐거나 만드는 중) → 7-1을 다시 불러 현재 상태 표시 / `DEMO_CLOSED`(429) 데모 회원이고 데모 전체 하루 AI 사용량 상한을 넘음(2차, USER-014)
- 비고:
  - 이후 진행 상태는 7-1로 확인합니다.
  - 다시 시도할 때 `status = generating`과 함께 `updated_at`을 지금 시각으로 바꿔, 5분을 새로 셉니다. 가이드 행이 없으면 새로 만듭니다.
  - 내부에서는 실패한 가이드의 `guide_id`로 `run_guide_generation(guide_id)`를 다시 부릅니다(7-7). 2차부터 `attempt_type="user_retry"`를 넘겨, `guide_attempts`에 [다시 시도]로 남깁니다(VERI-006).
  - 다시 시도는 2차 '다시 만들기 하루 3회'(GUIDE-005)에 세지 않습니다.

### 7-2-1. [POST] /api/v1/prescriptions/{prescription_id}/guides/regenerate (2차)
- 설명: 다 만든 가이드 화면의 [가이드 다시 만들기]. 복약·생활습관 가이드를 캐시 없이 새로 만들고, 이전 내용은 덮어씁니다.
- 인증: 필요
- 관련 요구사항: REQ-GUIDE-005, REQ-NFR-013(캐시를 거치지 않음)
- 관련 화면: D-2 가이드 보기(복약 가이드 완성 후 복약 탭과 내용이 완성된 생활습관 탭에 표시)
- 관련 테이블: `guides`(`regen_date`, `regen_count`)
- Path / Query: Path `prescription_id`
- Request Body: 없음
- Response Body (202): 7-2와 같은 모양

  ```json
  {
    "prescription_id": 123,
    "medication": { "guide_id": 9001, "status": "generating" },
    "lifestyle": { "guide_id": 9002, "status": "generating" }
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 처방·다른 회원의 처방 / `GUIDE_NOT_COMPLETED`(409) 복약 가이드가 다 만든 상태(`completed`·`completed_with_replacements`)가 아님("가이드를 다 만든 뒤에 다시 만들 수 있어요") → 7-1을 다시 불러 현재 상태 표시 / `RATE_LIMITED`(429) 오늘 3회를 다 씀("오늘은 더 이상 다시 만들 수 없어요") → 지금 가이드를 그대로 두고 안내만 표시 / `DEMO_NOT_ALLOWED`(403) 데모 회원(USER-014) → "카카오로 시작하면 쓸 수 있어요"
- 비고:
  - 횟수: 처방 하나에 하루 3회(KST 0시 기준)입니다. 복약 행의 `regen_date`·`regen_count`에만 셉니다(7-1·7-3이 복약 행을 대표로 씀). `regen_date`가 오늘이 아니면 `regen_count = 1`, 오늘이면 1을 더합니다. 3회째까지 받고 4회째에 429입니다.
  - 횟수는 누른 순간 씁니다. 새로 만들다 실패(`failed`)해도 돌려주지 않습니다. 실패하면 7-2 [다시 시도]로 만들고, 다시 시도는 횟수에 세지 않습니다.
  - 판단 전에 7-1과 같은 5분 시간 초과 처리를 거칩니다. 5분 넘게 멈춘 `generating`·`verifying`은 `failed`로 바뀐 뒤 409입니다.
  - 생활습관 가이드는 만드는 중(`generating`·`verifying`)만 아니면 함께 다시 만듭니다(`failed` 포함). 행이 없으면 7-2처럼 새로 만듭니다. 만드는 중이면 그대로 두고 응답에 지금 상태를 넣습니다.
  - 상태 확인·횟수·`generating` 변경은 복약 행을 잠그고(`select_for_update`) 한 트랜잭션에서 합니다. 동시에 두 번 눌러도 한 번만 세고 작업도 한 벌만 등록됩니다. 작업은 응답을 보낸 뒤 `enqueue_guide(guide_id, use_cache=False)`로 등록합니다(7-7, NFR-013).
  - 다시 만드는 동안은 `status = generating`, `content = NULL`이고(7-2와 같음), 진행 상태는 7-1로 확인합니다. `created_at`은 처음 만든 시각 그대로 둡니다.
  - 다시 만든 뒤 실패해서 [다시 시도]를 누르면 7-2 규칙대로 캐시를 씁니다. 같은 입력으로 만든 다른 가이드가 있으면 그 내용을 가져올 수 있습니다(12/14 결정).
  - 가이드 평가(7-B) 행은 지우지 않습니다(7-B 비고).
  - 다시 만들 때 `used_default_profile`도 지금 건강 프로필 기준(`health_profiles` 행이 있는지)으로 다시 넣습니다. 프로필을 넣은 뒤 다시 만들면 7-1 상단 배너가 사라집니다(#275 리뷰).
  - 자동 재생성(VERI-005)은 이 API에 넣지 않습니다. 검증 이력은 `enqueue_guide(..., attempt_type=manual_regenerate)`로 넘겨 `guide_attempts`에 남깁니다(VERI-006, 6-5).

### 7-3. [GET] /api/v1/guides
- 설명: 내 가이드 목록. 최근 처방 순입니다.
- 인증: 필요
- 관련 요구사항: REQ-GUIDE-004
- 관련 화면: D-1 가이드 목록
- 관련 테이블: `guides`, `prescriptions`, `prescription_items`
- Path / Query: Query `page`, `size`(1번 공통 규칙)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "items": [
      {
        "prescription_id": 123,
        "hospital_name": "가상내과의원",
        "prescribed_date": "2026-11-20",
        "drug_count": 3,
        "status": "completed_with_replacements",
        "is_outdated": false,
        "created_at": "2026-11-20T09:01:10+09:00"
      }
    ],
    "page": 1,
    "size": 20,
    "total": 1
  }
  ```
- 에러: 공통 에러만 사용
- 비고:
  - `status`는 복약 가이드 기준입니다.
  - 직접 입력한 처방은 `prescribed_date`가 `null`입니다. 이때 화면은 등록일을 "○월 ○일 등록"으로 보여 줍니다(11/23 설아님 결정, 4장과 같음).
  - 가이드가 하나도 없으면 `items: []`이고, 화면은 "처방을 등록하면 가이드가 만들어져요"와 처방 등록 버튼을 보여 줍니다(와이어프레임 D-1 문구).

### 7-4. [GET] /api/v1/chat/suggestions
- 설명: 채팅창을 처음 열 때 보여 줄 추천 질문 3개
- 인증: 필요
- 관련 요구사항: REQ-CHAT-001
- 관련 화면: F-1 챗봇
- 관련 테이블: `prescriptions`, `prescription_items`(복용 중인 약 이름)
- Path / Query: 없음
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "questions": [
      { "text": "가상정 먹고 술 마셔도 되나요?", "drug_name": "가상정" },
      { "text": "가상캡슐 식전에 먹어도 되나요?", "drug_name": "가상캡슐" },
      { "text": "함께 피해야 할 음식이 있나요?", "drug_name": null }
    ]
  }
  ```
- 에러: 공통 에러만 사용
- 비고:
  - LLM을 쓰지 않고, 틀 문장에 복용 중인 약 이름을 넣어 만듭니다(예: "{약 이름} 먹고 술 마셔도 되나요?"). 틀 문장과 기본 질문은 AI 파트가 정합니다.
  - 복용 중인 약이 없으면 기본 질문 3개를 돌려줍니다.
  - 약 이름 질문 2개와 공통 질문 1개를 돌려줍니다. 약이 1개면 두 질문에 같은 약을 넣습니다. 약 이름은 괄호 앞까지만 쓰고, 이름이 같은 약은 한 번만 씁니다.
  - 공공데이터와 연결되지 않은 약, 먹는 약인지 분명하지 않은 약(`drugs.is_oral`이 `true`가 아님), 이름에 크림·점안액 같은 말이 있는 약은 질문에 넣지 않습니다. 넣을 약이 없으면 기본 질문 3개를 돌려줍니다.
  - 기본 질문: "걷기 운동은 하루에 얼마나 하면 좋나요?", "짜게 먹는 습관은 어떻게 줄이나요?", "혈압 관리에 좋은 생활 습관이 있나요?"
  - '복용 중인 약'은 민정님 공용 함수로 고르고, 기준은 5-0 '복용 중'(시작일과 상관없이 종료일이 오늘 이후)입니다(11/23 유정님 리뷰). 7-6 프롬프트, 설아님 처방 목록과 같은 기준입니다.
  - 추천 질문을 누르면 7-6을 `is_recommended_question: true`로 부릅니다.

### 7-5. [POST] /api/v1/chat/sessions
- 설명: 채팅창을 열 때 새 대화방을 만듭니다.
- 인증: 필요
- 관련 요구사항: REQ-CHAT-001
- 관련 화면: F-1 챗봇
- 관련 테이블: `chat_sessions`
- Path / Query: 없음
- Request Body: 없음
- Response Body (201):

  ```json
  { "session_id": 77, "created_at": "2026-11-20T10:00:00+09:00" }
  ```
- 에러: 공통 에러만 사용
- 비고:
  - 1차는 대화 목록 화면이 없습니다. 채팅창을 열 때마다 새 대화방을 만들고, LLM에는 이 대화방의 최근 10턴만 보냅니다.
  - 대화방 제목(첫 질문 앞 20자)·목록·삭제는 2차(CHAT-003)입니다.
  - 2차(CHAT-003): 대화방 제목은 첫 질문을 저장할 때(7-6 ①) 가린 질문(`masked_content`)의 줄바꿈·연속 공백을 한 칸으로 줄인 앞 20자로 정합니다. 제목은 이후 질문에서 바뀌지 않습니다. 목록은 7-5-1, 내용은 7-5-2, 지우기는 7-5-3입니다.

### 7-5-1. [GET] /api/v1/chat/sessions (2차)
- 설명: 이전 대화 목록. 최근 대화 순입니다.
- 인증: 필요
- 관련 요구사항: REQ-CHAT-003
- 관련 화면: F-1 챗봇 상단 목록 아이콘
- 관련 테이블: `chat_sessions`
- Path / Query: Query `page`, `size`(1번 공통 규칙)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "items": [
      { "session_id": 77, "title": "지금 먹는 약이랑 가상진통정 같이", "updated_at": "2026-12-17T10:05:00+09:00" }
    ],
    "page": 1,
    "size": 20,
    "total": 1
  }
  ```
- 에러: 공통 에러만 사용
- 비고:
  - `updated_at`(마지막 질문 시각) 최신순, 같으면 `session_id` 큰 순입니다.
  - 질문 없이 열기만 한 대화방(`title`이 비어 있음)과 지운 대화방은 넣지 않습니다. 화면이 채팅창을 열 때마다 7-5로 대화방을 만들기 때문입니다.
  - 제목 규칙이 생기기 전(1차)에 만든 대화방은 제목이 없어 목록에 나오지 않습니다.
  - 대화방이 하나도 없으면 `items: []`입니다.

### 7-5-2. [GET] /api/v1/chat/sessions/{session_id}/messages (2차)
- 설명: 이전 대화를 다시 열 때 질문·답변을 오래된 순서로 돌려줍니다. 이어서 질문하면 7-6을 같은 `session_id`로 부릅니다.
- 인증: 필요
- 관련 요구사항: REQ-CHAT-003, REQ-VERI-007
- 관련 화면: F-1 챗봇
- 관련 테이블: `chat_sessions`, `chat_messages`
- Path / Query: Path `session_id`(`chat_sessions.id`)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "session_id": 77,
    "title": "지금 먹는 약이랑 가상진통정 같이",
    "messages": [
      {
        "message_id": 811, "role": "user", "message_type": "normal", "status": "completed",
        "content": "지금 먹는 약이랑 가상진통정 같이 먹어도 되나요?", "notice": null, "correction_note": null,
        "created_at": "2026-12-17T10:05:00+09:00"
      },
      {
        "message_id": 812, "role": "assistant", "message_type": "normal", "status": "completed",
        "content": "가상진통정은 지금 드시는 약과 …", "notice": null,
        "correction_note": "이 답변에는 처방과 다른 내용이 있을 수 있어요. 약을 바꾸거나 끊기 전에 의사·약사와 상의하세요.",
        "created_at": "2026-12-17T10:05:01+09:00"
      }
    ]
  }
  ```
- 에러: `NOT_FOUND`(404) 없는 대화방·다른 회원의 대화방·지운 대화방 → "대화방을 찾을 수 없어요"
- 비고:
  - `content`: 회원 질문은 가린 질문(7-6 `meta`의 `masked_content`), 답변은 저장된 답변입니다.
  - `notice`: 응급·범위 밖 안내 카드. DB 칸을 따로 두지 않고 `message_type`과 7-6 고정 문구로 만듭니다. 그 밖의 행은 `null`입니다.
    - `emergency_physical` → `{"type": "physical", "call": "119", "text": "…"}`. 화면은 119 카드 뒤에 `content`(LLM 답변)를 보여 줍니다. 한도를 넘어 안내만 보낸 답변은 `content`가 비어 있습니다(7-6 비고).
    - `emergency_self_harm` → `{"type": "self_harm", "call": "109", "text": "…"}`. `content`도 같은 문구입니다.
    - `out_of_scope` → `{"type": "diagnosis" / "prescription_change" / "unrelated", "text": "…"}`. `type`은 저장된 문구로 찾고, 문구가 바뀌어 찾지 못하면 `null`입니다(화면은 기본 안내 카드).
  - `correction_note`: 정정 안내(VERI-007). 검사에 걸린 답변만 값이 있습니다.
  - `status`: 답변 중(`streaming`)인 행은 넣지 않습니다. 60초가 지난 `streaming`(서버 재시작 등, 7-6 비고)은 `failed`로 보여 줍니다. `failed`는 `content`가 비어 있고, 화면은 "답변을 불러오지 못했어요"만 보여 줍니다([다시 보내기]는 방금 보낸 질문에만). 응급 질문은 `failed`여도 `notice`가 있고, 화면은 안내 카드를 먼저 보여 줍니다.
  - 출처(`sources`)는 DB에 저장하지 않아 이전 대화에서는 보여 주지 않습니다.

### 7-5-3. [DELETE] /api/v1/chat/sessions/{session_id} (2차)
- 설명: 대화방을 지웁니다.
- 인증: 필요
- 관련 요구사항: REQ-CHAT-003
- 관련 화면: F-1 대화 목록 → 삭제 → 확인 팝업
- 관련 테이블: `chat_sessions`
- Path / Query: Path `session_id`(`chat_sessions.id`)
- Request Body: 없음
- Response: 204 No Content
- 에러: `NOT_FOUND`(404) 없는 대화방·다른 회원의 대화방·이미 지운 대화방
- 비고:
  - `chat_sessions.deleted_at`만 기록하고 메시지 행은 남깁니다. 지운 뒤에는 7-5-1 목록에서 빠지고, 7-5-2·7-6·피드백·진료 준비에 추가(`chat_message_id`)는 404입니다.
  - 하루 사용량(CHAT-006)은 지운 대화방의 질문도 셉니다. 지웠다가 다시 물어 50회를 넘기지 못하게 하기 위해서입니다.
  - 확인 팝업 문구는 프론트가 가집니다(예: "대화를 지우면 다시 볼 수 없어요").

### 7-6. [POST] /api/v1/chat/sessions/{session_id}/messages
- 설명: 질문을 보내면 답변을 SSE(`text/event-stream`)로 조금씩 내려줍니다.
- 인증: 필요
- 관련 요구사항: REQ-CHAT-001·002·004·005·006, REQ-VERI-004·007
- 관련 화면: F-1 챗봇
- 관련 테이블: `chat_sessions`, `chat_messages`, `rag_documents`, `rag_chunks`, `prompt_versions`, `llm_call_logs`
- Path / Query: Path `session_id`(`chat_sessions.id`)
- Request Body:

  ```json
  { "content": "지금 먹는 약이랑 가상진통정 같이 먹어도 되나요?", "is_recommended_question": false }
  ```
  `content`는 앞뒤 공백을 뺀 1~500자입니다. 공백만 보내면 빈 질문으로 봅니다.
- Response Body (200, SSE): 이벤트는 아래 표 순서로 내려갑니다. `meta`와 `done`은 API가 보내고, 나머지는 AI 모듈이 만들어 API가 그대로 흘려보냅니다(백엔드 전달사항 2-4).

  | 순서 | event | 보내는 쪽 | 언제 | data |
  | --- | --- | --- | --- | --- |
  | 0 | `meta` | API | 질문을 저장한 직후 | `{"user_message_id": 811, "masked_content": "…"}`. 화면은 방금 보낸 질문을 이 값으로 바꿔 보여 줍니다 |
  | 1 | `emergency` | AI | 응급 표현이 있을 때, LLM보다 먼저 | `{"type": "physical", "call": "119", "text": "…"}` 또는 `{"type": "self_harm", "call": "109", "text": "…"}`. `self_harm`이거나 한도를 넘은 `physical`이면 답변 없이 바로 `done` |
  | 1' | `out_of_scope` | AI | 답할 수 없는 질문 | `{"type": "diagnosis" / "prescription_change" / "unrelated", "text": "…"}` → 바로 `done` |
  | 2 | `delta` | AI | 답변 글자 조각(여러 번) | `{"text": "지금 드시는"}` |
  | 3 | `correction` | AI | 답변 검사에 걸렸을 때, 답변을 저장한 뒤 (2차, VERI-007) | `{"types": ["forbidden"], "text": "이 답변에는 처방과 다른 내용이 있을 수 있어요. 약을 바꾸거나 끊기 전에 의사·약사와 상의하세요."}`. 통과·검사 오류면 보내지 않음 |
  | 4 | `sources` | AI | 답변이 끝났을 때 | `{"items": [{"drug_id": 1204, "name": "의약품개요정보(e약은요): 가상정"}]}`. 약 근거는 `drug_id`(질문·답변에 이름이 나온 복용 중인 약만, 아래 비고), 생활 지침 근거는 `rag_document_id`(`name`은 `rag_documents.title`) |
  | 5 | `done` | API | 마지막 | `{"message_id": 812, "show_profile_link": false}` |
  | - | `error` | AI | 도중에 실패 | `{"code": "EXTERNAL_API_ERROR", "message": "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요"}`. `error` 뒤에는 `done`을 보내지 않고 스트림을 닫습니다. 화면은 `error`도 끝으로 보고, `done`·`error` 없이 연결이 끊겨도 실패로 표시합니다 |

  일반 질문 예시:

  ```text
  event: meta
  data: {"user_message_id": 811, "masked_content": "지금 먹는 약이랑 가상진통정 같이 먹어도 되나요?"}

  event: delta
  data: {"text": "가상진통정은 "}

  event: delta
  data: {"text": "지금 드시는 약과 …"}

  event: sources
  data: {"items": [{"drug_id": 1204, "name": "의약품개요정보(e약은요): 가상정"}]}

  event: done
  data: {"message_id": 812, "show_profile_link": false}
  ```
- 에러: SSE를 열기 전에 막는 것 → `VALIDATION_ERROR`(422) 빈 질문(공백만 포함)·500자 초과 → 화면에서 먼저 막고(전송 버튼 비활성, 500자 넘게 입력 안 됨) 혹시 오면 "질문은 500자까지 입력할 수 있어요" / `NOT_FOUND`(404) 없는 대화방·다른 회원의 대화방 → 7-5로 새 대화방 만들기 / `ANSWER_IN_PROGRESS`(409) 앞 질문의 답변이 아직 나오는 중 → 전송 버튼 비활성 / `RATE_LIMITED`(429) 오늘 질문 50개(데모 회원 10개)를 다 씀(2차, CHAT-006) → "오늘 사용량을 모두 사용했어요. 내일 다시 이용해 주세요" / `DEMO_CLOSED`(429) 데모 회원이고 데모 전체 하루 AI 사용량 상한을 넘음(2차, USER-014). SSE 도중 실패는 `error` 이벤트로 보냅니다.
- 비고:
  - 처리 순서: ① 질문 가리기(`mask_text()`, 2차부터 회원 이름 포함) 후 저장 → `meta` ② 응급 표현 확인(규칙, LLM 호출 전) ③ 범위 확인(1차는 키워드, 범위 밖이면 고정 문구, LLM 안 부름) ④ 근거 검색(복용 중인 약(질문에 이름이 나온 약만, 없으면 모두) + 질문에 나온 약은 `drugs`, 생활 지침은 `search_chunks()`로 가린 질문과 관련된 `rag_chunks` 조각 5개(`source_type = guideline`, 2차부터 임베딩 검색 + 키워드 검색), 질문 임베딩은 `llm_call_logs`에 `purpose = embed`로 기록) ⑤ LLM 답변(`delta`, `max_tokens` 2,000, 생각 토큰 포함) ⑥ 답변 검사(`check_full()`, 2차부터 상표명 사전 `drug_names` 포함) ⑦ 답변 저장, 검사에 걸리면 `correction`(2차) ⑧ `sources`(약 근거는 [약 정보 근거]에 넣은 약 중 질문·답변에 나온 약만) → `done`
  - 이 비고의 ①~⑧은 위 처리 순서의 단계 번호입니다. 줄 앞의 번호는 그 단계의 보충 설명이라는 뜻이며, 한 단계에 설명이 여러 개면 같은 번호를 반복합니다.
  - `sources`의 약 근거: LLM의 [복용 중인 약]에는 상호작용을 판단하도록 복용 중인 약을 모두 넣지만, `sources`에는 [약 정보 근거]에 넣은 약 중 가린 질문(`masked_content`)이나 답변 전문에 이름이 나온 약만 넣습니다. 이름은 괄호·용량을 뗀 제품명(`노바스크정5밀리그람(암로디핀베실산염)` → `노바스크정`·`노바스크`)이나 염·수화물을 뗀 성분명(`암로디핀`)으로 찾습니다. 무기염 성분(`인산수소칼슘수화물`)은 염을 떼지 않고 `인산수소칼슘`으로 찾습니다(#305 리뷰). 나온 약이 없으면 약 근거는 넣지 않고, 생활 지침 근거(`rag_document_id`)는 그대로 보냅니다(12/17 디스코드 유정·설아, 설아 결정).
  - ③ 범위 확인도 같은 이름(괄호·용량을 뗀 제품명, 염·수화물을 뗀 성분명)으로 복용 중인 약을 찾습니다. 전체 이름(`가스모틴정5밀리그램(모사프리드시트르산염수화물)`)으로만 비교하면 "가스모틴정이랑 와인 같이 마셔도 돼요?"가 범위 밖이 됐습니다. 건강 관련 낱말에는 `마셔`·`마셨`과 술 이름(와인·맥주·소주·막걸리·위스키)을 더했습니다(12/17 설아 결정). 질문과 약 이름은 띄어쓰기를 지우고 NFKC·소문자로 맞춰 비교합니다(`울트라셋ER세미정` = `울트라셋er세미정`, #305 리뷰). 건강 관련 낱말에 자몽·커피·우유를 더했습니다(#305 리뷰). 건강 관련 낱말에 걷기·금연과 연고·파스·접종·백신을 더했고, 코딩 요청의 `프로그램`은 앱·웹·알림·자동화·컴퓨터 프로그램일 때만 막습니다(다이어트·걷기·금연 프로그램 통과, #299 리뷰).
  - ④ 질문에 나온 약(2차): 상표명 사전(`load_drug_names()`, ⑥ `check_full()`과 같은 사전)의 3글자 이상 줄기와 3글자 이상 성분명을 가린 질문의 낱말 맨 앞에서 가장 길게 찾습니다. 줄기 뒤에는 제형(정·서방정·캡슐)·조사·영문·숫자와 숫자 뒤 용량 단위(밀리그램·마이크로그램·그램)만 올 수 있습니다("아미오다론정", "아미오다론정200밀리그램", "타이레놀이랑", "이지엔6"). 낱말 중간("스테로이드"의 "로이드")과 다른 낱말의 앞부분("프로그램"의 "프로그")은 약으로 보지 않습니다. 사전의 공통 앞부분과 같은 일상 낱말(어린이·오메가·비타민·프로틴), 성분명과 같은 일상 낱말(카페인·니코틴·포도당·정제수·젤라틴)과 복용 중인 약 이름과 앞부분이 겹치는 줄기는 뺍니다. 성분명의 앞부분만 쓴 낱말("아세트")도 여러 약에 해당해 빼고, `chat_v2`가 정확한 이름을 묻습니다. 줄기마다 이름이 가장 짧은 먹는 약(`is_oral`이 false가 아닌 약) `drugs` 1개를 질문에 나온 순서(상품명 먼저, 그다음 성분명)로 최대 2개 넣습니다(허가정보 약 1개당 근거 최대 6,000자). 이미 고른 약의 성분명은 건너뜁니다("타이레놀(아세트아미노펜)" → 타이레놀 1개). 이름에 '수출용'이 든 제품은 같은 줄기의 국내 제품이 없을 때만 고릅니다. 근거에는 성분명을 함께 넣습니다(제품명에 성분명이 없는 약도 질문한 성분과 연결, #396 리뷰). 복용 중이 아닌 약의 `사용법`은 넣지 않습니다(용량·횟수 숫자를 안내하지 않는 기준, 12/29 로컬 답변 확인). 근거 제목 뒤에 `(복용 중이 아닌 약)`을 붙이고, [복용 중인 약]에는 넣지 않습니다. ⑥ `check_full()`의 `current_drugs`에는 제품명·성분명을 넘깁니다(근거에 준 성분명을 답변에 써도 정정하지 않게). `sources`에는 모두 넣습니다. ③ 범위 확인도 이 줄기를 약 이름으로 봅니다("타이레놀이랑 애드빌 같이 돼?"가 범위 밖이 되지 않게). 성분명만 쓴 질문은 이 줄기로 시작하는 제품이 없을 때 성분이 1개인 먹는 약 중 국내 제품을 먼저, 이름이 가장 짧은 1개를 넣습니다("아미오다론" → 코다론정, 12/29). 성분명은 전체 이름(`아미오다론염산염`)과 염·수화물을 뗀 이름(`아미오다론`) 모두로 찾습니다. 사전 조회가 실패하면 복용 중인 약 근거만으로 답합니다.
  - ④ 복용 중인 약의 원문(12/22): [약 정보 근거]에는 가린 질문에 이름(`sources`와 같은 이름)이 나온 복용 중인 약만 넣고, 나온 약이 없으면 모두 넣습니다. 이전 질문은 보지 않습니다(앞 질문의 약만 넣으면 "내 약 중에 자몽 조심할 거 있어?" 같은 다음 질문의 근거가 빠짐). [복용 중인 약] 목록과 ⑥ `check_full()`의 `current_drugs`는 그대로 모두입니다. 12/17까지는 상호작용을 판단하도록 복용 중인 약 원문을 모두 넣었으나, 이제 이름이 나온 약이 있으면 다른 복용 약 쪽 원문의 상호작용 문단은 넣지 않습니다(이름이 나온 약의 상호작용 문단과 [복용 중인 약]의 성분명으로만 판단). 모두 넣을 때 처방 20건 계정은 질문 하나에 입력이 약 2.8만 토큰이었고, 답변도 평균 660토큰으로 길어져 `max_tokens` 1,000에서 50건 중 16건이 잘렸습니다(12/21 t3.medium 챗봇 100명 측정). 그래서 `max_tokens`도 2,000(생각 토큰 포함)으로 올렸습니다.
  - ④ 생활 지침 검색을 하지 않는 질문(12/28): 가린 질문에 병원·약 낱말(병원·진료·의사·약사·약국·약·처방·처방전·복용·부작용·효능)이 있고, 나머지가 일상 낱말(오늘·내일·모레·내일모레·글피·어제·지난주·이번·다음·주·달·날·주말·평일·오전·오후·요일 이름·예약·가다·오다·되다·하다·받다·먹다·괜찮다·좋다·말·알리다·있다·때·주의·사항·점)뿐이면 `search_chunks()`를 부르지 않습니다(`has_guideline_topic()`, Kiwi 형태소 기준). 단, "약 먹는데 뭐 먹으면 좋아?"처럼 음식을 묻는 표현(`먹`과 `뭐`·`뭘`·`무엇`·`무얼`·`아무`·`어떤`이나 오타 `머`·`멀` 중 하나, 순서 무관)이 있으면 검색합니다(#391 리뷰). "내일 병원 가도 돼?"처럼 찾을 주제가 없는 질문에 관련 없는 문서가 `sources`로 나오지 않게 하기 위해서입니다. 질문에 나온 복용 중이 아닌 약 이름은 뒤에 붙은 제형·용량(200mg, 5/100밀리그램)과 함께 "약"으로 바꿔 확인합니다("코다론 처방 받았어" → "약 처방 받았어", 12/29). 약 이름 없이 "약 복용을 깜빡했어요"처럼 물어도 검색하지 않습니다. 약 설명 자료(등급 `약`)는 `rag_documents`에 넣지 않아(REQ-GUIDE-003 비고) 찾을 문서가 없기 때문입니다. 이때 복용 중인 약도 없으면 `chat_v2`가 약 이름을 되묻습니다. 복용 중이 아닌 약을 찾은 질문은 약 정보 낱말(효과·하루·용량·법·방법·성분·정보·설명·사용법·시간·며칠·식후·얼마)만 더 있어도 검색하지 않습니다("아미오다론 하루에 몇 번 먹어?"). 이때는 약 근거만으로 답변하고, `sources`에도 생활 지침 문서가 없습니다.
  - ④ 생활 지침 근거를 얻지 못한 경우(임베딩·키워드 검색 모두 결과 없음, 조각 조회 오류, 전체 2초 초과, 12/15 회의 결정): 생활 지침 근거 없이 약 근거만으로 답변을 계속합니다. 이때 `sources`에도 생활 지침 문서가 없습니다.
  - ④ 하이브리드 검색(2차, GUIDE-003): 임베딩 검색(코사인 거리)과 키워드 검색(`rag_chunks.search_text`, Kiwi 형태소 + BM25)에서 각각 최대 20개를 찾아 순위로 합친 뒤(RRF) 상위 5개를 사용합니다. 키워드 검색은 `content`가 100자 이상인 조각만 대상으로 합니다. 두 검색은 동시에 시작하고 각각 1.5초까지만 대기합니다. 한쪽이 실패하거나 1.5초를 넘으면 다른 쪽 결과만 사용하고, `search_text`가 비어 있으면 임베딩 검색 결과만 사용합니다.
  - 프롬프트에는 복용 중인 약(이름·성분명·복용법 요약·복용 시각), 건강 프로필(이름·이메일 제외, 나이는 나이대로), 최근 10턴을 넣습니다(CHAT-002). 복용 중인 약은 민정님 공용 함수로 고르고, 건강 프로필 필드 이름은 4장 응답 이름을 그대로 씁니다. 2차부터 오늘은 회원 일과의 날짜 경계 기준(`routine_today()`, 4-10)이고, 복용 시각은 그날 일과 종류 시간표 행의 쓰는 시각(`adjusted_time ?? calculated_time`)입니다. 복용 시각은 LLM이 다른 날(평일·주말) 시각으로 오해하지 않게 '오늘 복용 시각'으로 넣습니다. 확인 필요 회차는 시각을 넣지 않고, 그중 `meal_skipped` 회차는 '1회차 오늘 복용 시각 없음(그 끼니를 먹지 않는 날, 약사·의사에게 복용 시간 확인 필요)'처럼 회차 안내를 함께 넣습니다(시각만 빠지면 LLM이 복용법 요약의 그 끼니 회차를 안내할 수 있음. LLM이 약을 건너뛰라는 뜻으로 오해하지 않게 홈 `meal_skipped` 안내와 같은 약사·의사 확인, #334 리뷰). 끼니나 복용법을 몰라 시각이 없는 회차(`meal_unknown`·`timing_unknown`)는 '2회차 복용 시간 확인 필요'(회차가 여럿이면 '2·3회차')처럼 회차 번호를 함께 넣습니다(7-1 `unconfirmed_dose_nos`와 같은 기준, #369 리뷰). 사용량 상한은 KST 0시 그대로입니다(#304 리뷰).
  - POST + `Authorization` 헤더를 쓰므로 프론트는 `EventSource` 대신 `fetch` 스트림으로 받습니다(설아님 참고). 배포는 nginx가 프론트와 `/api/`를 함께 내보내므로(ARCHITECTURE D2, 11/27 회의 안건 1) nginx 설정에서 SSE 응답 버퍼링 끄기와 대기 시간을 챙깁니다(ARCHITECTURE 6장 nginx 항목). 첫 배포 때 스트림이 한 번에 몰려오지 않고 조금씩 오는지 확인합니다.
  - 서버가 답변 중에 재시작되면 답변 메시지가 `streaming`에 남아 대화방이 막힙니다. 그래서 `ANSWER_IN_PROGRESS`는 `streaming` 메시지가 **60초 안에** 만들어졌을 때만 돌려주고, 60초가 지난 `streaming`은 `failed`로 바꾼 뒤 새 질문을 받습니다. 이렇게 `failed`가 된 질문은 하루 사용량에서 차감하지 않습니다(2차, CHAT-006). 60초가 지난 `streaming`은 하루 한도를 검사하기 전에 회원의 모든 대화방에서 찾아 바꿉니다.
  - 건강 프로필이 없으면 약 정보만으로 답하고, 대화방에서 처음 한 번만 `show_profile_link: true`를 보냅니다.
  - 신체 응급(`physical`)은 빨간 카드로 119 안내를 먼저 보여 주고 이어서 답변합니다. 자해·자살(`self_harm`)은 109 안내만 보여 주고 일반 답변을 하지 않습니다(CHAT-004). 하루 한도(`RATE_LIMITED`)나 데모 전체 상한(`DEMO_CLOSED`)을 넘은 뒤에도 응급 표현이 있는 질문은 429로 막지 않고 `meta` → `emergency` → `done`만 보냅니다(2차). 이때는 신체 응급도 답변을 이어 가지 않으며, LLM을 부르지 않고 하루 사용량에서 차감하지 않습니다(#261 리뷰).
  - 범위 밖 안내는 LLM을 쓰지 않는 고정 문구입니다. '진료 준비에 추가' 버튼은 2차(MED-015)에 붙입니다.
  - 회원이 중간에 연결을 끊으면 API가 AI 생성을 닫고, AI는 LLM 호출도 함께 멈춥니다(비용).
  - 정정 안내(2차, VERI-007): `check_full()` 결과로 `verify_status`를 정합니다. 통과는 `passed`, 걸림은 `corrected`, 검사 오류(`check_result` NULL)는 `not_needed`입니다. 질문 행과 자해·자살(109) 안내 행, 범위 밖 안내 행도 `not_needed`입니다. 신체 응급(119)은 안내 뒤 이어지는 LLM 답변을 검사합니다. 한도를 넘어 안내만 보낸 신체 응급 행은 `not_needed`입니다. `corrected`이면 고정 문구를 `correction_note`에 저장하고 `correction` 이벤트로 보냅니다. 문구는 LLM을 쓰지 않고 걸린 종류와 관계없이 하나입니다. 대화 이력(CHAT-003)은 `correction_note`를 그대로 보여 줍니다. 스트리밍 중 금지 표현 실시간 거르기와 용량 숫자 검사는 3차입니다(12/17).
  - ERD 저장 값: `physical` → `message_type: emergency_physical`, `self_harm` → `emergency_self_harm`, `out_of_scope` → `out_of_scope`, `error` → `status: failed`. 응급 종류는 ① 답변 행을 만들 때 저장합니다(답변이 `failed`가 되어도 7-5-2 안내 카드 유지).
  - 하루 사용량(2차, CHAT-006): 회원 한 명이 하루 50개까지 질문할 수 있고 KST 0시에 초기화합니다. 데모 회원은 하루 10개이고 차감 규칙은 같습니다(USER-014, 4장 `POST /auth/demo`). 단, 서버 설정 `DEMO_LIMITS_OFF=true`(데모데이)이면 데모 회원도 하루 50개입니다(REQ-USER-014 비고).
    - 차감함: 답변이 끝난 일반 질문. 추천 질문 버튼도 1개로 셉니다. 지운 대화방의 질문도 그대로 셉니다(7-5-3).
    - 차감하지 않음: 응급 안내(`physical`·`self_harm`), 범위 밖 안내(`out_of_scope`), 답변 생성 실패(`failed`, 도중에 연결이 끊긴 것 포함). 질문을 저장할 때 먼저 세고, 이렇게 끝나면 `chat_messages.counts_toward_quota`를 `false`로 바꿔 돌려줍니다.
    - 확인은 질문을 저장하기 전에 잠금 없이 합니다. 같은 대화방의 동시 질문은 `ANSWER_IN_PROGRESS`로 막히지만, 여러 대화방에서 동시에 보내면 한도를 몇 개 넘을 수 있습니다. 비용을 줄이기 위한 제한이라 받아들입니다(#261 리뷰). 구현 `app/services/chat_quota.py`

### 7-7. 내부 함수: `start_guide_generation(db, prescription_id, background_tasks)`
- 설명: 확정된 처방으로 복약 가이드와 생활습관 가이드를 따로, 동시에 만들기 시작합니다. 바로 돌아오고, 실제 생성은 백그라운드에서 합니다.
- 부르는 곳: 민정님 `create_prescription()`의 마지막 단계(사진 확정·직접 입력 공통)
- 관련 요구사항: REQ-GUIDE-001·002·003·006·007, REQ-VERI-005, REQ-NFR-006
- 관련 테이블: `guides`, `guide_attempts`(2차, 6-5), `prompt_versions`, `llm_call_logs`, `drugs`(약 정보·주의사항), `health_profiles`·`user_conditions`(생활습관 주제), `rag_documents`
- 입력: `db`(요청의 DB 세션. `create_prescription()`과 같은 트랜잭션에서 가이드 행을 만들기 위함), `prescription_id`, `background_tasks`(FastAPI `BackgroundTasks`). `db`와 `background_tasks`는 요청 핸들러에서 `create_prescription()`을 거쳐 넘겨받습니다
- 출력: 만든 `guide_id` 2개(`medication`, `lifestyle`). 진행 상태는 7-1로 확인합니다.
- 처리 순서:
  1. `create_prescription()`과 같은 트랜잭션 안에서 `guides`에 두 행을 `status = generating`으로 만들고, 가이드마다 `run_guide_generation(guide_id)`를 `background_tasks`에 등록합니다. 등록된 작업은 응답을 보낸 뒤(트랜잭션 커밋 뒤) 실행됩니다.
  2. 확정 처방(`get_confirmed_prescription()`, 설아), 건강 프로필, 복용 시각(`dose_schedules`)을 읽습니다. 처방이 없으면(`PrescriptionNotFoundError`) `failed`로 바꿉니다.
  3. 근거 모으기
     - 복약 가이드: 약마다 `drug_id`로 공공데이터(`drugs`)를 읽고 `build_drug_sources()`(`app/services/medication_guide.py`)로 LLM에 보낼 원문을 고릅니다.
       - e약은요: `precautions`·`side_effects`를 그대로 씁니다.
       - 허가정보: `side_effects`가 비어 있어서 `precautions`를 문단으로 나눠 '이상반응·부작용' 문단을 부작용 원문으로 쓰고, 과량투여·보관·저장·임상검사·임상시험·약동학·약리·독성·동등성 문단은 주의사항에서 뺍니다.
       - 병원 갈 증상 원문(`see_doctor_source`): 위 두 원문에서 `중지`·`즉시`가 들어간 줄과, `의사와 상의`·`의사 또는 약사와 상의`가 `나타나`·`생기`·`증상`과 같은 줄에 있는 줄만 모읍니다. 비어 있으면 LLM 응답과 상관없이 `see_doctor_if`는 빈 목록입니다.
       - 원문은 칸마다 약 1개당 최대 3,000자로 줄 단위로 자릅니다(5분 안에 생성·검증). LLM이 쓴 항목은 칸별 최대 `cautions` 3개, `side_effects` 3개, `see_doctor_if` 2개만 씁니다.
       - 공공데이터에 없는 약(`has_public_data: false`)은 LLM에 보내지 않고 세 칸을 빈 목록으로 둡니다.
       - LLM에 보낼 약이 3개 이상이면 한 번에 최대 2개씩 비슷한 크기로 나눠 동시에 부르고 하나로 합칩니다(5개면 1개·2개·2개). 호출마다 `llm_call_logs`에 한 줄씩 남고, 하나라도 실패하면 그 가이드는 `failed`입니다. Haiku high로 약 4개를 한 번에 부르면 52.7~66.6초이고 3번 중 1번은 답이 잘립니다(12/19 측정). 모델은 Haiku, effort `high`, `max_tokens` 16,000(생각 토큰 포함), 호출 한 번 제한 60초입니다.
     - 근거 검색(GUIDE-003, `rag_chunks`)은 1차 가이드에 쓰지 않습니다. 1차 자료는 약과 연결되지 않은 생활 지침이고, 질환 관리 근거는 2차입니다(7-1 `sources`).
     - 생활습관 가이드: `topics_for(건강 프로필)`로 볼 주제를 정하고, 약마다 `select_lifestyle_lines(drugs.precautions, topics)`로 줄을 골라 (약, 주제)별 카드로 묶습니다. 이상반응·과량투여·보관·기타·임상검사·약동학 문단과 "영향이 없었다" 같은 결과 문장은 빠집니다(#113). 65세 이상 주제는 주의하라는 말 없이 고령자의 용량·시험 결과만 적은 줄과 "노인성 난청"처럼 나이 조건이 아닌 줄도 뺍니다. "감량하는 등 주의한다"처럼 주의·증상·검사·상담을 말하는 줄과, 제목에 신중·경고·금기·말 것이나 "의사와 상의할 것"처럼 상담하라는 말이 있는 문단의 줄은 남깁니다. "일반적 주의"·"사용상의 주의" 문단은 줄 내용으로 정합니다(`lifestyle_rules_v2`, #264·#360 리뷰).
  4. 숫자 칸과 `easy_text`는 확정 처방 값으로 코드 틀을 채우고, LLM은 설명 칸만 씁니다. 생활습관은 카드마다 `text`·`my_situation`만 LLM이 쓰고 나머지 칸은 코드가 채웁니다. 생활습관 프롬프트(`guide_lifestyle_v2`)에는 아래를 넣습니다.
     - 고른 줄을 쉬운 말로 풀되 새로운 의학 정보를 더하지 않기
     - '투여하지 말 것' 같은 금기는 "이 약을 드시면 안 돼요"가 아니라 "의사·약사에게 꼭 알려 주세요"로만 쓰기(VERI-004 ⓐ)
     - 금기가 아닌 카드도 "드시면 안 돼요" 대신 "~을 피하는 게 좋아요"로 쓰기(VERI-004 ⓐ)
     - 원문에 다른 약 이름이 있어도 쓰지 않기(VERI-004 ⓑ)
     - 원문의 약 용량(mg)·횟수 숫자를 옮겨 쓰지 않기(VERI-004 ⓓ). 약과 상관없는 숫자는 "하루 세 잔 이상"처럼 `잔`·`시간` 단위로만 쓰고 `회`·`정`·`mg`은 쓰지 않기(검사가 숫자 뒤 단위로 판단)
     - 회원 질환(`user_conditions`)에 없는 질환은 "○○ 질환이 있는 분은"처럼 일반 문장으로만 쓰기(VERI-004 ⓒ)
     - `my_situation`은 회원의 건강 프로필 주제로만 쓰기
  5. `status = verifying`으로 바꾸고 `verify_guide()`(채민)로 검증합니다. 생활습관은 `text`·`my_situation`만 검사하고 `source_text`는 건너뜁니다.
  6. 통과 → `completed` / 틀린 항목이 있으면 7-1 비고의 표대로 문장을 바꾸고 `check: "fallback"`(생활습관은 카드 빼기, 금기 카드는 고정 문장으로 바꾸기) → `completed_with_replacements` / LLM 오류·응답 형식 오류(빈 문장 포함)·5분 초과 → `failed`(`content = NULL`) / 약 단위 실패(`fail_reasons`의 `item_id`가 `null`)·검증 함수 오류(`VerifyError`)·문장 대체 중 오류 → `failed`(`content = NULL`)
  - 2차(VERI-006): 6번 상태를 저장할 때 `completed`·`completed_with_replacements`면 `WrittenGuide.mark()`를 씌웁니다. 복약 가이드는 `mark_verified()`로 통과 문장에 `check: "verified"`를 붙이고(7-1 비고 기준), 생활습관 가이드는 그대로 둡니다. 그리고 상태를 바꾸기 직전에 `record_guide_attempt()`(6-5)로 이번 시도를 `guide_attempts`에 한 줄 남깁니다(두 가이드 모두). 생성 단계 예외로 `failed`가 될 때도 남깁니다(경로별 줄은 6-5 표).
    - 시도 종류는 `run_guide_generation(guide_id, attempt_type=...)`로 받습니다. 첫 생성 `initial`(기본값), 7-2 [다시 시도] `user_retry`, GUIDE-005 다시 만들기 `manual_regenerate`.
    - 시도 기록의 `prompt_version_id`는 가이드 종류에 맞는 프롬프트(`MEDICATION_PROMPT`·`LIFESTYLE_PROMPT`)의 버전입니다. 등록 안 된 프롬프트면 `NULL`. `guides.prompt_version_id`는 `_write_medication()`·`_write_lifestyle()`이 저장합니다(#264).
  - 3차(VERI-003): 복약 가이드의 `WrittenGuide.mark()`는 `mark_verified()` 대신 `check_evidence(content, drugs, user_id=guide.user_id)`(6-6, 비동기)입니다. 임베딩 호출은 그 가이드 회원으로 `llm_call_logs`에 `purpose = embed`로 남습니다. 실패해도 상태는 그대로이고 표시만 없습니다.
  - 검증 호출: 복약 가이드는 `verify_guide(guide, prescription, guide_id=…, kind="medication")`, 생활습관 가이드는 같은 함수에 `kind="lifestyle"`, `user_conditions`(회원 기저질환 코드)를 넘깁니다. 1차는 다시 쓰기가 없어 가이드마다 한 번만 부르고, 시도 횟수 인자(`attempt_no`·`is_last_attempt`)는 넘기지 않습니다(6장과 같음).
    - 두 가이드 모두 `drug_names=await load_drug_names()`(6-4)도 넘깁니다. 사전 조회는 5분 제한 안에서 하고, DB 오류가 나면 `failed`로 처리합니다(VERI-004 ⓑ, #224 리뷰).
  - 약 단위 실패(숫자 불일치·빠진 약)는 코드 틀 때문에 생기지 않아야 합니다. 만약 생기면 코드 오류로 보고 기록을 남긴 뒤 그 가이드를 `failed`로 처리합니다.
- 비고:
  - 1차 실행 방식: `start_guide_generation(db, prescription_id, background_tasks)`로 인자를 받아 FastAPI `BackgroundTasks`로 돌립니다(민정님 질문 ①안). `asyncio.create_task()`(②안)는 트랜잭션 커밋 전에 작업이 시작돼 가이드 행을 못 읽을 수 있어서 쓰지 않습니다. 그래서 `create_prescription()`도 `background_tasks`를 받아 자기 `db` 세션과 함께 넘겨 주세요(OCR 확정·직접 입력 두 API 모두). 가이드 행은 넘겨받은 `db`로 만듭니다. `start_guide_generation()`은 커밋하지 않고, 커밋은 `create_prescription()`을 부른 API(`POST /prescriptions`, `POST /scans/{scan_id}/confirm`)가 합니다(4장과 같음). 2차에 `ai_worker`로 옮길 때 같은 `run_guide_generation(guide_id)`를 그대로 부릅니다(백엔드 전달사항 2-3).
  - `run_guide_generation()`은 백그라운드에서 **DB 세션을 새로 열어서** 씁니다. 요청 핸들러의 세션은 응답 후 닫히기 때문입니다.
  - 두 가이드 모두 `verify_guide()` 검증까지 연결했습니다(복약 12/07, 생활습관 12/12). 생활습관 가이드는 고른 줄이 없으면 LLM을 부르지 않고 `items: []`로 `completed` 처리합니다.
  - 생활습관 가이드는 생성할 때 `health_profiles` 행이 없으면 `used_default_profile = true`로 저장합니다.
  - `guides.prompt_version_id`에는 생성에 쓴 프롬프트 버전을 저장합니다(7-B 평가 집계). 캐시를 다시 쓴 복약 가이드도 같습니다. LLM을 부르지 않은 생활습관 가이드는 `NULL`입니다.
  - 1회 용량의 `min`·`max`·`parsed`는 ERD에 칸이 없어 `get_confirmed_prescription()`(설아)이 `dose_text`를 표현 사전(채민)으로 읽어 만듭니다. 직접 입력은 `min = max`입니다(✅ 5장 `get_confirmed_prescription()` 반영)
  - LLM을 부를 때마다 `llm_call_logs`에 목적·모델·토큰·응답 시간·성공 여부·프롬프트 버전을 남깁니다. 질문·답변 본문과 개인정보는 남기지 않습니다(NFR-004·006).
  - (2차, USER-014) `llm_call_logs.is_demo`에는 호출할 때 회원이 데모 회원(`users.signup_type = demo`)이었는지 적습니다. LLM 클라이언트(답변 스트림 포함)와 임베딩 호출이 시작할 때 회원을 한 번 조회해 정하므로, 호출 중이나 24시간 뒤에 데모 회원이 지워져도 값이 남습니다. 회원이 없는 호출은 `false`입니다. 데모 전체 하루 AI 사용량 상한은 오늘(KST) `is_demo = true` 행 중 `purpose = embed`를 뺀 수로 셉니다(4장 `POST /auth/demo`).
  - 프롬프트는 코드 파일로 두고 배포할 때 `prompt_versions`에 버전을 등록합니다(`guide_medication_v2`, `guide_lifestyle_v2`, `chat_v2`). Temperature는 보내지 않고, 가이드는 구조화 출력(JSON 스키마)으로 형식을 고정합니다(NFR-017, ARCHITECTURE D7).

<!-- 유정 END -->

---

## 7-A. 내 화단 (2차)

<!-- 설아 START -->

담당: 설아(날짜 칸·순응도, REQ-MED-006 / 지난달 화단 넘겨 보기, REQ-MED-020 3차) · 재경(연속 기록 칸 추가, REQ-MED-018·019 / 쉼표, REQ-MED-024 3차) · 관련 화면: A-3 · 관련 테이블: `intake_logs`, `daily_flowers`, `users`

> 12/11 채민 제안, 재경 동의(#249 리뷰). 순응도를 보여 줄 복약 통계(MED-021)가 12/9 회의에서 3차로 내려가, 화단 위쪽에 7일·30일 순응도를 함께 보여 줍니다. 연속 기록(`streak`)·포인트(`point_balance`)는 각 담당이 이 응답에 칸을 더합니다.

### [GET] /api/v1/gardens/me
- 설명: 이번 달(또는 `month`로 고른 지난달) 화단의 날짜 칸(꽃·빈 흙·빈 칸·쉼표)과 연속 기록, 어제까지 최근 7일·30일 복약 순응도를 돌려줍니다.
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-MED-006, REQ-MED-018, REQ-MED-019, REQ-MED-020(3차), REQ-MED-024(3차)
- 관련 화면: A-3 내 화단(화단 앨범)
- 관련 테이블: `intake_logs`(읽기), `daily_flowers`(읽기), `garden_profiles`(읽기, `longest_streak`, `rest_token_week`)
- Query: `month` (선택, `YYYY-MM`) — 볼 달. 생략하면 이번 달(오늘이 속한 달). 가입한 달(`users.created_at`의 KST 달) ~ 이번 달만 됩니다(화단 앨범, REQ-MED-020 3차)
- Request Body: 없음
- Response Body (200):

  ```json
  {
    "month": "2026-12",
    "today": "2026-12-11",
    "prev_month": "2026-11",
    "next_month": null,
    "streak": 5,
    "rest_tokens_left": 1,
    "point_balance": 150,
    "days": [
      { "date": "2026-12-01", "state": "flower", "flower_code": "tulip" },
      { "date": "2026-12-03", "state": "soil" },
      { "date": "2026-12-07", "state": "rest" },
      { "date": "2026-12-11", "state": "empty" }
    ],
    "adherence": {
      "last_7_days": { "percent": 86, "taken_count": 6, "scheduled_count": 7 },
      "last_30_days": { "percent": 80, "taken_count": 8, "scheduled_count": 10 }
    }
  }
  ```
  - `month`: 보고 있는 달. `today`: 보는 달과 상관없이 오늘. 오늘은 회원 일과의 날짜 경계 기준(`routine_today()`, 4-10)이라 일과가 없으면 00:00~03:00은 어제이고, 이번 달·순응도 기간도 이 오늘로 정합니다.
  - `prev_month`·`next_month`: 넘겨 볼 수 있는 앞·뒤 달. 가입한 달이면 `prev_month`, 이번 달이면 `next_month`가 `null` → 화면은 그 화살표를 끕니다.
  - `streak` (2차, REQ-MED-018, 담당: 재경): 어제(또는 오늘 이미 다 먹었으면 오늘 포함)까지 이어진 연속 복용 완료 일수(오늘·어제는 `routine_today()` 기준, 4-10). 기록이 없으면 `0`. 복용 예정이 없는 날(필요시 약만 있는 날 포함)과 쉼표(`is_rest_day = true`)를 사용한 날은 연속을 끊지 않고 건너뛰어 계산합니다(1일로 세지 않음). 최장 연속 기록(`garden_profiles.longest_streak`)도 같은 기준으로 셉니다(쉼표로 이어진 연속 포함, REQ-MED-024).
  - `rest_tokens_left` [3차] (REQ-MED-024, 담당: 재경): 이번 주(일요일~토요일, `routine_today()` 기준, 4-10) 남은 쉼표 개수(`0` 또는 `1`, 주 1회 제공). 3차 구현 전 응답에는 이 칸이 포함되지 않습니다.
  - `point_balance` (2차, REQ-MED-022, 담당: 설아): 지금 포인트(7-H). `garden_profiles`가 없으면 `0`.
  - `days[].flower_code` (2차, REQ-MED-023, 담당: 설아): 꽃 칸이면 그 꽃의 `flower_types.code`. 기본 꽃이거나 꽃이 아닌 칸은 `null`.
  - `days`: 보는 달 1일 ~ 말일 전부. 달력 앞뒤 빈칸(요일 맞추기)은 화면이 그립니다. 지난달은 모든 날이 지난날이라 `flower`·`soil`·`rest`·`empty`(예정 없던 날)만 나옵니다.
  - `state`

    | 조건 | state |
    | --- | --- |
    | 그날 `daily_flowers` 행이 있고 `is_rest_day = false` | `flower` |
    | 그날 `daily_flowers` 행이 있고 `is_rest_day = true` [3차] | `rest` (쉼표) |
    | 오늘보다 앞선 날, 꽃·쉼표 없음, 그날 필요시 약이 아닌 기록이 1건 이상 | `soil` (빈 흙) |
    | 그 밖: 기록 없는 날, 오늘(아직 안 끝남), 미래 | `empty` (빈 칸) |
  - `adherence`: 순응도 = 복용 완료(`taken`) 횟수 ÷ 복용 예정 횟수 × 100. 보는 달과 상관없이 늘 어제까지 7일·30일입니다(화단 위쪽 고정).
    - 기간: 어제까지 7일(오늘−7 ~ 오늘−1), 30일(오늘−30 ~ 오늘−1). 오늘(`routine_today()`)은 아직 안 끝나서 뺍니다.
    - 필요시 약 기록(`is_as_needed = true`)은 셈에서 뺍니다(홈 일주일 줄과 같은 기준).
    - `percent`는 0.5에서 올림한 정수. 한 번이라도 놓쳤으면 올림으로 100이 되지 않게 최대 99(예: 209/210 → 99). 예정이 0건이면 `null` → 화면은 "기록이 없어요"
- 에러: `VALIDATION_ERROR`(422) `month` 형식 오류(`2026-13`, `202611`) 또는 가입한 달보다 앞·이번 달보다 뒤 → `fields.month` "볼 수 없는 달이에요". 화면은 `prev_month`·`next_month`로 화살표를 꺼서 미리 막습니다. 그 밖은 1장 공통(401, 403 `PROFILE_REQUIRED`)
- 비고:
  - 조회만 합니다. 지난날 `pending`은 안 먹은 것으로 세지만 `missed`로 바꾸지 않습니다(바꾸는 것은 4장 `GET /intakes`).
  - 쿼리: 날짜별 집계 한 번(오늘까지 전체 기록. `streak`이 보는 달·30일을 넘어 이어질 수 있음) + 보는 달 꽃 조회 한 번 + 오늘까지 쉼표 날 조회 한 번. 조회만 해서 트랜잭션 없이 읽습니다. 구현 `app/services/garden_service.py`, 응답 모양 `app/dtos/garden.py`
  - 화면 문구는 숫자와 "기록이 없어요"만 씁니다. 복용을 다그치거나 권하는 문장은 넣지 않습니다.
  - `is_rest_day = false` 필터링이 필요한 곳 (쉼표 날이 꽃으로 집계되지 않도록 각 담당 반영):
    - 5장 `GET /home`의 `week[].bloomed` · `flower.bloomed`, 4장 `GET /intakes` · `PATCH /intakes`의 `flower` (민정·설아)
    - 7-D 통계: 한 달 '피운 꽃 N송이', 1년 잔디 `flower`, 그달 최장 연속 기록 (채민)
    - MED-022 포인트 지급·회수 판정 (설아)

### [POST] /api/v1/gardens/me/rest-day [3차]
- 설명: 놓친 날(빈 흙)에 주간 쉼표 토큰(주 1회, 일요일~토요일 기준)을 사용해 연속 기록(`streak`)이 끊기지 않도록 보호합니다(REQ-MED-024).
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-MED-024(3차), REQ-MED-018
- 관련 화면: A-3 내 화단(빈 흙 날짜 선택 → 쉼표 사용)
- 관련 테이블: `users`(잠금), `garden_profiles`, `daily_flowers`, `intake_logs`(읽기)
- Request Body:
  ```json
  {
    "date": "2026-12-03"
  }
  ```
- Response Body (200):
  ```json
  {
    "date": "2026-12-03",
    "state": "rest",
    "streak": 5,
    "rest_tokens_left": 0
  }
  ```
- 에러:
  - `VALIDATION_ERROR` (422): 오늘 또는 미래 날짜, 복용 예정 기록이 없던 날, 복약 체크 수정 가능 기간(`오늘−3일` ~ `어제`)을 벗어난 날짜(`fields.date`)
  - `REST_DAY_NOT_ALLOWED` (409): 이미 꽃이 피었거나 쉼표를 사용한 날일 때 → 화면 문구 `"이미 꽃이 피었거나 쉼표를 사용한 날이에요"`
  - `REST_TOKEN_USED` (409): 이번 주(일요일~토요일) 쉼표를 이미 사용했을 때 → 화면 문구 `"이번 주 쉼표를 이미 사용했어요"`
- 처리 순서 (한 트랜잭션, 이 API가 커밋):
  1. `users` 회원 행을 먼저 잠급니다(`select_for_update`) — 체크·취소와 동일하게 동시 두 번 클릭 시 주간 쉼표가 중복 차감되지 않도록 합니다.
  2. 요청한 `date`가 `오늘−3일` ~ `어제`(`routine_today()` 기준, 4-10) 범위이고, 해당 날짜에 필요시 약이 아닌 복용 기록이 1건 이상 있는지 검증합니다.
  3. 해당 날짜에 이미 `daily_flowers` 행(꽃 또는 쉼표)이 있으면 `409 REST_DAY_NOT_ALLOWED`를 반환합니다.
  4. `garden_profiles.rest_token_week`가 이번 주(일요일 시작 주, `routine_today()` 기준, 4-10)와 같으면 `409 REST_TOKEN_USED`를 반환합니다.
  5. 회원의 `garden_profiles` 행이 없으면 만들고, `daily_flowers`에 `is_rest_day = true` 행을 생성하고, `garden_profiles.rest_token_week`를 이번 주로 갱신한 뒤 재계산된 `streak`와 `rest_tokens_left: 0`을 반환합니다.
- 비고:
  - `#280`에서 홈 요일 줄과 1년 잔디 주 시작일이 일요일(일~토)로 맞춰짐에 따라, 쉼표 주간 초기화 기준도 동일하게 **일요일 시작 주(일~토)**를 사용합니다.
  - 쉼표(`is_rest_day = true`)로 보호된 날은 연속 기록(`streak`)만 이어 주고, 꽃 개수(`bloomed`)나 포인트(MED-022)는 올라가지 않습니다.
  - 쉼표가 이미 적용된 날(`is_rest_day = true`)에 회원이 뒤늦게 약을 복용 완료 체크하더라도 `[내부] judge_flower()`는 쉼표 행을 지우거나 덮어쓰지 않고 그대로 유지합니다.

<!-- 설아 END -->

---

## 7-B. 만족도 평가 (2차)

<!-- 설아 START -->

담당: 설아(REQ-GUIDE-008) · 관련 화면: D-2(가이드), F-1(챗봇 답변, 실제 챗봇 연결 뒤) · 관련 테이블: `feedbacks`(읽기·쓰기), `guides`·`chat_messages`·`chat_sessions`(읽기)

> 12/11 채민 제안, #260 리뷰에서 팀장 확인. 가이드·답변 하나에 회원 1명이 평가 1개를 남기고, 다시 누르면 같은 행을 덮어씁니다. '아쉬움' 사유에서 '기타'를 고르면 100자까지 짧은 글을 받습니다. 7-1(유정 섹션)은 고치지 않고, 화면이 평가를 따로 불러옵니다.

### 7-B-0. 공통 모양

- 요청 본문 (`PUT`)

  ```json
  { "rating": "not_helpful", "reason": "etc", "reason_text": "글씨가 너무 작아요" }
  ```

  | 칸 | 값 | 규칙 |
  | --- | --- | --- |
  | `rating` | `helpful`(도움됨) / `not_helpful`(아쉬움) | 필수 |
  | `reason` | `hard_terms`(용어가 어려워요) / `lack_info`(정보가 부족해요) / `inaccurate`(정확하지 않아요) / `etc`(기타) / `null` | `not_helpful`일 때만 고를 수 있고, 안 골라도 됨 |
  | `reason_text` | 문자열 / `null` | `reason = etc`일 때만. 앞뒤 공백을 지우고 1~100자, 빈 글은 `null`. 저장 전에 `mask_text()`로 개인정보를 가림(NFR-004, 2차부터 회원 이름 포함) |

- 응답 본문 (`GET`·`PUT` 공통, 200)

  ```json
  { "rating": "not_helpful", "reason": "etc", "reason_text": "글씨가 너무 작아요", "updated_at": "2026-12-11T15:20:00+09:00" }
  ```
  - 아직 평가가 없으면 네 칸 모두 `null`입니다(404가 아님).
  - `reason_text`는 가린 뒤 저장된 글을 그대로 돌려줍니다.
- 에러 코드 (이 섹션에서 추가)

  | code | HTTP | 언제 |
  | --- | --- | --- |
  | `FEEDBACK_NOT_ALLOWED` | 409 | 아직 평가할 수 없는 대상(만드는 중·실패한 가이드, 끝나지 않았거나 실패한 답변)에 `PUT`을 보냄 |

- 저장할 때 대상의 `prompt_version_id`를 함께 적습니다(프롬프트 버전별 만족도, REQ-VERI-006). 다시 누르면 그때의 버전으로 바뀝니다.
- `(user_id, guide_id)`, `(user_id, chat_message_id)`가 각각 유일합니다. 동시에 두 번 눌러도 행은 하나만 남고 나중 값이 이깁니다.
- 데모 회원(`users.signup_type = demo`, USER-014)도 평가를 남길 수 있지만, 만족도를 집계할 때는 뺍니다. 데모 회원은 24시간 뒤 지워지므로 평가도 함께 지워집니다.

### [GET] /api/v1/guides/{guide_id}/feedback
- 설명: 이 가이드에 내가 남긴 평가를 돌려줍니다. D-2가 탭을 열 때 부릅니다.
- 인증: 필요 (`get_request_user`)
- 관련 요구사항: REQ-GUIDE-008
- 관련 화면: D-2
- Path: `guide_id` — 7-1 응답의 `medication.guide_id`·`lifestyle.guide_id`
- Response Body (200): 7-B-0 응답 본문
- 에러: `NOT_FOUND`(404) 없는 가이드·다른 회원의 가이드("가이드를 찾을 수 없어요")
- 비고: 가이드 상태와 상관없이 부를 수 있습니다(만드는 중이면 보통 `null`).

### [PUT] /api/v1/guides/{guide_id}/feedback
- 설명: 이 가이드에 '도움됨 / 아쉬움'과 사유를 남깁니다. 이미 있으면 덮어씁니다.
- 인증: 필요 (`get_request_user`)
- 관련 요구사항: REQ-GUIDE-008
- 관련 화면: D-2 하단 `이 가이드가 도움이 되었나요?`
- 관련 테이블: `feedbacks`(쓰기, `target_type = guide`), `guides`(읽기)
- Request Body: 7-B-0 요청 본문
- Response Body (200): 7-B-0 응답 본문
- 에러:
  - `NOT_FOUND`(404) 없는 가이드·다른 회원의 가이드
  - `FEEDBACK_NOT_ALLOWED`(409) 가이드 상태가 `completed`·`completed_with_replacements`가 아님("가이드를 다 만든 뒤에 평가할 수 있어요")
  - `VALIDATION_ERROR`(422) 7-B-0 규칙 위반. `fields` 예: `{"reason": "'아쉬움'을 골랐을 때만 사유를 고를 수 있어요"}`, `{"reason_text": "'기타'를 골랐을 때만 적을 수 있어요"}`
- 비고: 가이드 다시 만들기(REQ-GUIDE-005, 채민)는 같은 가이드 행을 덮어써서 평가도 그대로 남습니다. 다시 만들어도 평가 행은 지우지 않습니다. 행의 `prompt_version_id`가 이전 버전을 가리켜 버전별 분석에는 그대로 맞고, 회원은 [바꾸기]로 새로 남깁니다(12/11 #260 리뷰).

### [GET] /api/v1/chat/messages/{message_id}/feedback
- 설명: 이 챗봇 답변에 내가 남긴 평가를 돌려줍니다.
- 인증: 필요 (`get_request_user`)
- 관련 요구사항: REQ-GUIDE-008(챗봇에도 같은 방식)
- 관련 화면: F-1 (실제 챗봇 연결 뒤. 지금 7-6은 가짜 응답이라 메시지 번호가 실제 행이 아님)
- Path: `message_id` — 7-6 `done` 이벤트의 `message_id`(답변 행)
- Response Body (200): 7-B-0 응답 본문
- 에러: `NOT_FOUND`(404) 없는 답변·다른 회원의 대화·지운 대화방(`deleted_at`)·회원 질문 행(`role = user`)("답변을 찾을 수 없어요")

### [PUT] /api/v1/chat/messages/{message_id}/feedback
- 설명: 이 챗봇 답변에 '도움됨 / 아쉬움'과 사유를 남깁니다. 이미 있으면 덮어씁니다.
- 인증: 필요 (`get_request_user`)
- 관련 요구사항: REQ-GUIDE-008
- 관련 화면: F-1 답변 말풍선 아래
- 관련 테이블: `feedbacks`(쓰기, `target_type = chat_message`), `chat_messages`·`chat_sessions`(읽기)
- Request Body: 7-B-0 요청 본문
- Response Body (200): 7-B-0 응답 본문
- 에러:
  - `NOT_FOUND`(404) GET과 같음
  - `FEEDBACK_NOT_ALLOWED`(409) 답변 상태가 `completed`가 아님(`streaming`·`failed`, "답변이 끝난 뒤에 평가할 수 있어요")
  - `VALIDATION_ERROR`(422) 7-B-0 규칙 위반
- 비고: 109 안내만 나가는 자해 위험 답변(`emergency_self_harm`)에는 화면에서 버튼을 띄우지 않습니다.

구현: `app/services/feedback_service.py`, 응답 모양 `app/dtos/feedback.py`, 라우터 `app/apis/v1/feedback_routers.py`.

<!-- 설아 END -->

---

## 7-C. 알약 확인 (3차)

<!-- 설아 START -->

담당: 설아(REQ-EXT-001) · 관련 화면: 알약 확인(새 화면, 설계만, 디자인 설아) → C-2 약 상세 · 관련 테이블: `drug_pill_features`(읽기, [3차]), `prescriptions`·`prescription_items`·`drugs`(읽기), `llm_call_logs`(쓰기)

> 12/14 채민 결정. 후보는 **회원이 지금 먹고 있는 처방 약 안에서만** 고릅니다(처방에 없는 약은 나오지 않음). Claude 비전이 사진에서 각인·모양·색을 글자로 뽑고, 서버가 식약처 낱알식별 정보(`drug_pill_features`)와 규칙으로 점수를 매깁니다. 요구사항의 '확률'은 모델이 낸 확률이 아니라 이 **일치 점수**(0~100)입니다.
>
> 12/14 팀장 결정(#269 리뷰): 일정 때문에 설계까지만 하고 구현하지 않습니다. 구현하게 되면 이 절 끝 '구현할 때 지킬 점'을 따릅니다.

### [POST] /api/v1/pill-checks
- 설명: 알약 사진 한 장을 받아, 지금 먹는 처방 약 중 닮은 약 후보를 점수가 높은 순으로 최대 3개 돌려줍니다. 비전 호출 한 번이라 바로 응답합니다(1-2의 비동기 작업 아님).
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-EXT-001
- 관련 화면: 알약 확인 → 후보를 누르면 C-2 약 상세(`GET /prescription-items/{prescription_item_id}`)
- 관련 테이블: `drug_pill_features`·`prescriptions`·`prescription_items`·`drugs`(읽기), `llm_call_logs`(쓰기)
- Path / Query: 없음
- Request Body (`multipart/form-data`):

  | 칸 | 필수 | 설명 |
  | --- | --- | --- |
  | `image` | O | 사진 1장. jpg·png, 10MB까지(파일 내용으로 판단) |

- Response Body (200):

  ```json
  {
    "is_confident": true,
    "reason": null,
    "candidates": [
      {
        "prescription_item_id": 1301,
        "drug_id": 1024,
        "drug_name": "다올정 10mg",
        "image_url": "https://.../daol10.jpg",
        "score": 85,
        "matched": ["print", "shape", "color"]
      },
      {
        "prescription_item_id": 1302,
        "drug_id": 1025,
        "drug_name": "다올캡슐 5mg",
        "image_url": null,
        "score": 25,
        "matched": ["color"]
      }
    ]
  }
  ```
  - `candidates`: 점수 높은 순, 최대 3개. 점수가 0인 약과, 아래 점수 계산의 '각인' 칸에서 **뺌**인 약은 넣지 않습니다. 점수가 같으면 `prescription_item_id`가 작은 것부터.
  - `drug_name`·`image_url`은 `drugs` 값(약 상세와 같음). `image_url`이 없으면 `null`이고 화면은 기본 약 그림을 씁니다.
  - `score`: 일치 점수 0~100 정수(아래 계산). 후보끼리 나눠 합이 100이 되게 하지 않습니다(약이 하나뿐이어도 닮지 않았으면 낮게 나옴).
  - `matched`: 맞은 특징 `print`(각인) / `shape`(모양) / `color`(색). 화면이 "각인·모양이 같아요"처럼 이유를 보여 줄 때 씁니다.
  - `is_confident`: 1등 점수가 50 이상이고, 1등의 각인 점수가 0이 아니고, 2등보다 15점 이상 높으면(후보가 하나면 앞의 두 조건만) `true`. 각인이 맞지 않은 약은 모양·색만으로 50점이 돼도 확실하다고 하지 않습니다. `false`면 화면은 후보 위에 '정확히 알아보기 어려워요'와 촬영 가이드를 다시 보여 줍니다(REQ-EXT-001 예외).
  - `reason`: `is_confident`가 `false`인 이유. `true`면 `null`. 화면은 값마다 아래 문구를 후보 위에 보여 줍니다.

    | `reason` | 언제 | `candidates` | 화면 문구 |
    | --- | --- | --- | --- |
    | `low_score` | 1등이 50 미만이거나 1등의 각인 점수가 0 | 있음 | "정확히 알아보기 어려워요. 각인이 잘 보이게 밝은 곳에서 다시 찍어 주세요" |
    | `ambiguous` | 1등이 확실 조건을 넘었지만 2등과 15점 미만 차이(예: 각인 없는 흰 원형정이 여럿) | 있음 | "닮은 약이 여러 개예요. 각인이 보이는 면으로 다시 찍어 주세요" |
    | `no_match` | 비전은 알약을 읽었지만 후보가 0개(모두 0점이거나 각인이 달라 뺌) | 빈 목록 | "지금 드시는 약 중에서 닮은 약을 찾지 못했어요. 처방에 없는 약일 수 있으니 약사에게 확인해 주세요" |
    | `not_a_pill` | 사진에서 알약을 찾지 못함 | 빈 목록 | "알약을 찾지 못했어요. 알약 한 개만 가까이 찍어 주세요" |
    | `no_pills` | 지금 먹는 약 중 낱알 정보가 있는 약이 없음. 비전을 부르지 않음 | 빈 목록 | "지금 드시는 약 중에 알약 정보가 있는 약이 없어요" |
- 점수 계산 (100점 만점, 앞면·뒷면 중 더 잘 맞는 쪽 기준):

  | 특징 | 배점 | 맞음 |
  | --- | --- | --- |
  | 각인 | 50 | 아래 '각인 비교' 표 |
  | 모양 | 25 | 낱알식별 `DRUG_SHAPE` 값(원형·타원형·장방형 등)이 같으면 25 |
  | 색 | 25 | 사진의 색 중 하나가 `COLOR_CLASS1`·`COLOR_CLASS2` 중 하나와 같으면 25 (캡슐은 두 칸이 양쪽 반의 색) |

  각인 비교: 비교 전에 대문자로 바꾸고 공백·하이픈·점과 낱알식별의 '마크'·'분할선' 표기를 없앱니다(정규화). '한 글자 차이'는 편집 거리(글자 하나 바꾸기·넣기·빼기) 1이고, **정규화한 두 글자가 모두 3자 이상일 때만** 봅니다. 2자 이하 각인(예: `A`, `5`)은 한 글자가 다르면 다른 약입니다.

  | 사진 각인 | 약 각인(앞·뒷면) | 각인 점수 |
  | --- | --- | --- |
  | 있음 | 한 면이라도 같음 | 50 |
  | 있음 | 같은 면은 없고, 3자 이상이면서 한 글자 차이인 면이 있음 | 25 |
  | 있음 | 그 밖(다름, 또는 양면 모두 각인 없음) | **뺌**(후보에 넣지 않음) |
  | 없음 | 각인 없는 면이 있음 | 15(약한 근거) |
  | 없음 | 양면 모두 각인 있음 | 0(사진이 각인을 못 읽었을 수 있어 빼지는 않지만 `is_confident`는 `false`) |

- 후보 범위: 회원의 처방 약 줄 중 복용 중이거나 시작 전인 줄(5-0 '복용 중'과 같은 기준: 시작일 + 총 일수 − 1 ≥ 오늘(KST)), `drug_id`가 있고 `drug_pill_features`가 있는 약. 같은 약이 여러 처방에 있으면 `prescriptions.created_at`이 가장 늦은 처방의 약 줄 하나만.
- 에러: `VALIDATION_ERROR`(422) `image` 없음 / `FILE_TOO_LARGE`(413)·`UNSUPPORTED_FILE_TYPE`(415, "jpg, png 파일만 올릴 수 있어요")·`INVALID_FILE`(422) → 6-3과 같은 코드 / `RATE_LIMITED`(429) 하루 20회 초과 → "오늘은 더 이상 확인할 수 없어요" / `EXTERNAL_API_ERROR`(502) 비전 호출 실패·20초 초과(동시 호출 대기·재시도 포함) → "사진을 확인하지 못했어요. 잠시 후 다시 시도해 주세요"
- 비고:
  - 사진은 저장하지 않습니다. 긴 변 1024px로 줄이고 EXIF를 뺀 JPEG로 바꾼 뒤 비전에만 보내고 버립니다. 비전 결과(각인 글자 등)도 로그에 남기지 않고, `llm_call_logs`에 호출 기록(`purpose = pill_identify`)만 남깁니다.
  - 처리 순서: 파일 검사 → 후보 조회(없으면 `no_pills`로 끝, 비전을 부르지 않아 횟수에 안 셈) → 하루 20회 확인 → 비전.
  - 하루 20회는 오늘(KST) `llm_call_logs`의 `pill_identify` 행 수로 셉니다. 실패한 호출도 셉니다. 세기와 호출 사이에 잠금이 없어 동시에 보내면 20회를 조금 넘을 수 있고, 호출 기록 저장이 실패한 호출은 세지 않습니다(`POST /scans`와 같은 수준으로 허용).
  - 비전에는 사진만 보내고 회원의 약 목록은 보내지 않습니다. 비전은 각인·모양·색만 답하고, 어떤 약인지는 서버 규칙이 정합니다.
  - 개인정보: 사진에는 `mask_lines()` 같은 가리기를 할 수 없어서, 화면 촬영 가이드에 '알약만 찍어 주세요(약봉투 글자가 나오지 않게)'를 넣고, 프롬프트는 알약에 새겨진 각인 말고 다른 글자는 옮기지 않게 하며, 응답 스키마에서 각인을 20자로 자릅니다(NFR-004, ARCHITECTURE 결정 기록).
  - 화면 문구는 "이 약과 닮았어요"처럼 확인을 돕는 표현만 씁니다. 복용 여부·중단을 권하는 문장은 넣지 않고, 아래에 "정확한 확인은 약사에게 물어보세요"를 늘 표시합니다.
  - 구현한다면 둘 파일: `app/apis/v1/pill_check_routers.py`, `app/services/pill_check_service.py`(후보 조회·점수), `app/services/pill_vision.py`(Claude 비전), 응답 모양 `app/dtos/pill_check.py`
- 구현할 때 지킬 점(#269 리뷰):
  - 비전 호출은 `get_llm_client().complete()`에 사진 인자(예: `images: list[bytes] | None`)를 더해 씁니다. 클라이언트를 새로 만들지 않습니다(동시 호출 제한 10개 공유). 지금 설정은 1회 25초 + SDK 재시도 1회라서, 대기·재시도를 포함한 전체를 `asyncio.wait_for(..., timeout=20)`으로 감쌉니다.
  - 사진 줄이기는 `scan_upload.py`의 `_check_image()`(4천만 픽셀 한도)와 `_REENCODE_LIMIT`(프로세스 안에서 한 번에 1장)을 같이 쓰고, `run_in_threadpool` 안에서 합니다.
  - 응답 스키마의 `shape`·`colors`는 낱알식별 `DRUG_SHAPE`·`COLOR_CLASS1/2` 값 목록을 enum으로 고정합니다(목록에 없으면 `기타`). 이렇게 하지 않으면 `white`와 `하양`이 0점이 됩니다.
  - `matched`의 `print`는 각인 50점일 때만 넣습니다.
  - `drug_pill_features` 적재는 식약처 의약품 낱알식별 정보 API로 합니다. 공공데이터포털 이용허락 범위를 확인해 D10에 적습니다.
  - 실제 사진으로 먼저 측정합니다(처방 약 10개 이상, 약마다 앞·뒷면 2장). 각인을 맞게 읽은 비율이 70% 미만이면 읽은 각인을 회원이 고쳐 다시 계산하는 방식을 더합니다.
  - 비전 결과·사진은 로그·`llm_call_logs` 본문에 남기지 않고, 예상 못 한 에러도 종류 이름만 남깁니다(`run_scan_job`과 같음).
  - 점수 계산은 비전 없이 돌 수 있는 함수로 두고, 위 '각인 비교' 표의 줄마다 테스트를 둡니다(2자 각인 한 글자 차이, 사진만 각인 있음 포함).

<!-- 설아 END -->

---

## 7-D. 복약 통계 (3차)

<!-- 설아 START -->

담당: 설아(REQ-MED-021, 12/14 재경 → 채민, 12/19 채민 → 설아) · 관련 화면: A-4 복약 통계(A-3 내 화단의 `통계` 버튼) · 관련 테이블: `intake_logs`, `daily_flowers`

> 12/14 채민·재경 결정. 계산은 7-A 내 화단과 같은 규칙(필요시 약 제외, 어제까지, `percent` 올림·최대 99·예정 0건이면 `null`)이라 두 화면 숫자가 어긋나지 않습니다. 한 달 탭 최장 연속은 그달 안에서 셉니다(전체 최장 기록 MED-018과 다름, 재경 동의).

### [GET] /api/v1/stats/me
- 설명: 고른 기간(일주일·한 달·1년)의 복약 통계를 돌려줍니다. 탭을 누를 때마다 그 기간만 부릅니다.
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-MED-021
- 관련 화면: A-4 복약 통계
- 관련 테이블: `intake_logs`(읽기), `daily_flowers`(읽기)
- Query: `period` (필수) — `week` / `month` / `year`. 지난 기간으로 넘겨 보기는 없습니다.
- Request Body: 없음
- Response Body (200): 공통 칸 + `period`에 맞는 칸 하나만 값이 있고 나머지 둘은 `null`

  ```json
  {
    "period": "week",
    "today": "2026-12-14",
    "week": {
      "start": "2026-12-07",
      "end": "2026-12-13",
      "adherence": { "percent": 82, "taken_count": 23, "scheduled_count": 28 },
      "days": [
        { "date": "2026-12-07", "weekday": "mon", "adherence": { "percent": 100, "taken_count": 4, "scheduled_count": 4 } }
      ],
      "time_slots": [
        { "slot": "morning", "adherence": { "percent": 100, "taken_count": 7, "scheduled_count": 7 } },
        { "slot": "lunch", "adherence": { "percent": 43, "taken_count": 3, "scheduled_count": 7 } },
        { "slot": "dinner", "adherence": { "percent": 93, "taken_count": 13, "scheduled_count": 14 } },
        { "slot": "bedtime", "adherence": { "percent": null, "taken_count": 0, "scheduled_count": 0 } }
      ],
      "most_missed_slot": "lunch"
    },
    "month": null,
    "year": null
  }
  ```

  `period=month`일 때 `month` 칸:

  ```json
  { "month": "2026-12", "adherence": { "percent": 80, "taken_count": 40, "scheduled_count": 50 }, "flower_count": 9, "representative_flower_code": "tulip", "longest_flower_run": 5 }
  ```

  `period=year`일 때 `year` 칸:

  ```json
  {
    "year": 2026,
    "representative_flower_code": "daisy",
    "days": [{ "date": "2026-01-01", "state": "empty" }],
    "months": [{ "month": "2026-01", "adherence": { "percent": null, "taken_count": 0, "scheduled_count": 0 } }]
  }
  ```

  - `adherence`: 7-A와 같은 모양·계산. 순응도 = 복용 완료(`taken`) 횟수 ÷ 복용 예정 횟수 × 100, 필요시 약 기록(`is_as_needed = true`) 제외, 지난날 `pending`은 안 먹은 것으로 셈(상태는 바꾸지 않음). 오늘은 아직 안 끝나서 순응도에서 뺍니다. 예정이 0건이면 `percent = null` → 화면은 "기록이 없어요"
  - `today`와 기간의 '오늘'은 7-A와 같이 `routine_today()` 기준(4-10)입니다. 일과가 없으면 00:00~03:00은 어제입니다.
  - `week`: 어제까지 7일(오늘−7 ~ 오늘−1). 7-A `last_7_days`와 같은 범위라 `week.adherence`와 같은 값입니다.
    - `days`: 7개, 날짜 오름차순. `weekday`는 `mon`~`sun`
    - `time_slots`: 항상 4개, 순서 `morning`·`lunch`·`dinner`·`bedtime`. 기록 한 건의 시간대는 ① 복용 조건이 취침 전(`bedtime`)이면 `bedtime` ② 끼니(`meal`)가 있으면 아침·점심·저녁 ③ 그 밖(식간·n시간 간격·조건 없음)은 복용 시각으로 04:00~10:59 `morning`, 11:00~15:59 `lunch`, 16:00~20:59 `dinner`, 21:00~03:59 `bedtime` ④ 시각도 없으면 시간대 셈에서만 뺍니다.
    - `most_missed_slot`: 놓친 횟수(예정 − 완료)가 2회 이상인 시간대 중 순응도가 가장 낮은 것. 같으면 위 순서에서 앞선 것, 없으면 `null`
  - `month`: 이번 달(오늘이 속한 달)
    - `adherence`: 1일 ~ 어제. 1일이면 `null`
    - `flower_count`: 이번 달 꽃 수(오늘 핀 꽃 포함)
    - `longest_flower_run`: 이번 달 안에서 꽃이 연속으로 핀 최장 일수. 예정이 없는 날(7-A `empty`)은 건너뛰고(REQ-MED-018과 같은 기준), 예정이 있었는데 꽃이 없는 지난날(`soil`)에서만 끊습니다. 오늘은 꽃이 피었으면 셉니다. 지난달에서 이어진 것은 세지 않습니다.
  - `month`와 `year`의 `representative_flower_code`: 해당 기간 오늘까지 가장 많이 피운 꽃의 코드. 동률이면 현재 상점 가격이 높은 순, 다시 같으면 마지막 개화일이 최근인 순. 종류가 없는 기록은 데이지로 세며 가격 미지정은 0점, 개화 기록이 없으면 `daisy`.
  - `year`: 올해 1/1 ~ 12/31(오늘이 속한 해)
    - `days`: 올해 모든 날. `state`는 7-A와 같은 규칙(`flower`·`soil`·`empty`). 잔디 그래프에 씁니다.
    - `months`: 12개. 월별 순응도(그 달 1일 ~ 말일과 어제 중 앞선 날). 이번 달 이후 달은 `null`
- 에러: `VALIDATION_ERROR`(422) `period`가 없거나 `week`·`month`·`year`가 아님(`fields.period`). 그 밖에는 1장 공통(401, 403 `PROFILE_REQUIRED`)
- 비고:
  - 조회만 합니다(트랜잭션 없이 읽음). 쿼리: 날짜별 집계 한 번 + 꽃 조회 한 번, 일주일은 시간대용으로 7일치 기록을 한 번 더 읽습니다. 새 테이블 없음.
  - 화면 문구는 숫자·사실과 "기록이 없어요"만 씁니다(`most_missed_slot`은 "놓치기 쉬운 시간대: 점심"). 복용을 다그치거나 권하는 문장은 넣지 않습니다(REQ-NFR-018).
  - 구현: `app/services/stat_service.py`, 응답 모양 `app/dtos/stat.py`, 라우터 `app/apis/v1/stat_routers.py`

<!-- 설아 END -->
---

## 7-E. 진료 준비 질문 목록 (2차)
<!-- 재경 START -->
담당: 재경(REQ-MED-015) · 관련 테이블: `visit_questions`, `prescriptions`, `prescription_items`, `guides`, `chat_messages`

- 기본 규칙:
  - 모든 엔드포인트는 인증이 필요합니다(`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`).
  - 없는 항목이거나 다른 회원의 질문·처방·가이드·챗봇 답변에 접근하면 모두 같은 문구(`"질문을 찾을 수 없어요"`)로 `404 NOT_FOUND`를 반환합니다(AGENTS.md 5장).
  - 질문 출처(`source`): `auto`(시스템 자동 고정 문구) / `button`(가이드·챗봇 '진료 준비에 추가' 버튼) / `manual`(회원 직접 작성).
  - 질문 이유(`reason`)와 기본 대상(`target`):
    - `pharmacy`(약국에 물어볼 것): `routine_conflict`(일과로 조건 불가), `time_adjusted`(조건 벗어난 시간 변경), `dur_warning`(병용 주의·같은 성분), `condition_check`(복용 조건 확인), `verify_failed`(검증 대체된 약 정보)
    - `hospital`(병원에 물어볼 것): `chat_out_of_scope`(처방 변경·진단 질문), `user_written`(직접 작성 기본값)
    - 회원이 `PATCH`로 `hospital` ↔ `pharmacy`를 언제든 옮길 수 있습니다.
  - 개인정보 보호(`NFR-004`): `question_text`와 `answer_memo`는 저장할 때 `mask_text()`로 개인정보를 가린 뒤 `encrypt_text()`(AES-256)로 암호화하고, 조회할 때 `decrypt_text()`로 복호화합니다. 2차부터 회원이 쓴 글은 회원 이름(`User.name`)도 이름표 없이 가립니다. 자동 추가 문구에는 회원 이름이 없어 넘기지 않습니다.
  - 자동 추가(`source = auto`): 일과 충돌(`MED-009`), 조건 벗어난 시각 변경(`MED-010`), 병용 주의(`MED-007`), 복용 조건 확인(`MED-008`) 발생 시 LLM 없이 상황별 고정 문구로 추가합니다(연결 예정). 같은 `(user_id, reason, prescription_item_id)`의 `source = auto` 질문은 부분 유니크 인덱스로 중복을 막고, 기존 질문이 `해결됨`(`resolved_at != null`) 상태였다면 새로 만들지 않고 다시 엽니다.
  - 일과 변경·처방 수정으로 원인이 해소되면 삭제하지 않고 `resolved_at`을 기록해 `is_resolved: true`('해결됨')로 표시합니다(연결 예정).
  - 처방 삭제(`MED-004`) 시 처방을 지우기 전 같은 트랜잭션에서 해당 처방의 자동 질문(`source = auto`) 중 `is_asked = false`인 항목을 함께 삭제합니다(연결 예정).

### [GET] /api/v1/visit-questions
- 설명: 진료 준비 질문 목록과 병원·약국 탭별 총 개수를 조회합니다.
- Query: `target` (선택) — `hospital` / `pharmacy` (생략 시 전체)
- Response Body (200):
  ```json
  {
    "hospital_count": 1,
    "pharmacy_count": 2,
    "questions": [
      {
        "id": 1,
        "source": "auto",
        "reason": "routine_conflict",
        "reason_label": "일과로 복용 조건을 지키기 어려워요",
        "question_text": "생활 일과상 타이레놀정500밀리그램의 복용 조건(1일 3회 식후)을 지키기 어려운데, 언제 복용하면 될까요?",
        "target": "pharmacy",
        "prescription_id": 10,
        "prescription_item_id": 21,
        "drug_name": "타이레놀정500밀리그램",
        "hospital_name": "다올내과의원",
        "guide_id": null,
        "chat_message_id": null,
        "is_asked": false,
        "answer_memo": null,
        "is_resolved": false,
        "resolved_at": null,
        "created_at": "2026-12-14T18:00:00+09:00"
      }
    ]
  }
  ```
- 비고:
  - 정렬 순서: 미해결(`is_resolved: false`) → 해결됨(`is_resolved: true`), 그 안에서 미확인(`is_asked: false`) → 확인함(`is_asked: true`), 최신 등록순(`created_at DESC, id DESC`).
  - `hospital_count`와 `pharmacy_count`는 `target` 쿼리 필터와 무관하게 회원의 전체 질문(미확인·확인함·해결됨 모두 포함)을 기준으로 계산합니다.

### [POST] /api/v1/visit-questions
- 설명: 회원이 질문을 직접 작성(`source = manual`)하거나, 가이드 대체 항목(`VERI-005`)·챗봇 처방 변경 안내(`CHAT-005`) 아래 '진료 준비에 추가' 버튼(`source = button`)으로 질문을 추가합니다.
- Request Body:
  ```json
  {
    "source": "manual",
    "question_text": "아침 약을 깜빡했을 때 점심에 같이 먹어도 되나요?",
    "target": "hospital",
    "reason": "user_written",
    "prescription_id": null,
    "prescription_item_id": null,
    "guide_id": null,
    "chat_message_id": null
  }
  ```
- 입력 규칙:
  - `source`: `manual`(기본값) 또는 `button`만 허용 (`auto`는 422 `fields.source`).
  - `question_text`: 필수, 공백 제외 1~200자 (`fields.question_text`).
  - `reason`: `manual`일 때 생략하면 `user_written`. `button`일 때는 `verify_failed`·`chat_out_of_scope`만 허용하며(`fields.reason`), 생략하면 `guide_id`가 있을 때 `verify_failed`, `chat_message_id`가 있을 때 `chat_out_of_scope`로 자동 설정합니다.
  - `target`: 선택 (`hospital` / `pharmacy`), 생략하면 `reason`의 기본값 사용.
  - `prescription_id`, `prescription_item_id`, `guide_id`, `chat_message_id`: 선택 (버튼 추가 시에는 `guide_id` 또는 `chat_message_id` 중 하나 필수, 누락 시 422 `fields.source`).
- Response Body (201): 생성(또는 중복 반환)된 단건 질문 객체 (`GET`의 `questions[]` 항목과 동일)
- 에러:
  - `NOT_FOUND` (404): 존재하지 않거나 다른 회원의 처방·처방 약·가이드·챗봇 답변(삭제된 대화 포함)
  - `VALIDATION_ERROR` (422): 빈 문자열·200자 초과(`fields.question_text`), 허용되지 않은 `source`(`fields.source`)·`reason`(`fields.reason`), 처방과 약 불일치(`fields.prescription_item_id`), 가이드와 처방 불일치(`fields.guide_id`)
- 비고:
  - 직접 작성(`source = manual`)은 같은 약(`prescription_item_id`)에도 여러 질문을 등록할 수 있습니다.
  - 같은 챗봇 답변(`chat_message_id`)에서 `chat_out_of_scope` 버튼을 중복으로 누르면 새로 만들지 않고 기존 질문을 `201`로 반환합니다.

### [PATCH] /api/v1/visit-questions/{question_id}
- 설명: 질문의 병원/약국 구분(`target`), '물어봤어요' 체크(`is_asked`), 답변 메모(`answer_memo`), 직접 작성 질문 문구(`question_text`)를 수정합니다. 보낸 칸만 수정합니다.
- Request Body:
  ```json
  {
    "target": "pharmacy",
    "is_asked": true,
    "answer_memo": "다음 진료 전까지 임의로 용량을 바꾸지 말라고 안내받음"
  }
  ```
- 입력 규칙:
  - `question_text`: `source = manual`인 질문만 수정 가능 (`auto`·`button` 수정 시 422 `fields.question_text`), 공백 제외 1~200자.
  - `target`: `hospital` / `pharmacy` (`null` 전달 시 422 `fields.target`).
  - `is_asked`: `true` / `false` (`null` 전달 시 422 `fields.is_asked`).
  - `answer_memo`: 최대 500자 (`null` 또는 공백만 보내면 메모 삭제). 답변 메모 저장으로 처방이 자동 변경되지는 않습니다.
- Response Body (200): 수정된 단건 질문 객체
- 에러:
  - `NOT_FOUND` (404): 없는 질문이거나 다른 회원의 질문
  - `VALIDATION_ERROR` (422): 자동·버튼 질문 문구 수정 시도(`fields.question_text`), 글자 수 초과(`fields.question_text` / `fields.answer_memo`), 필수 값 `null` 전달

### [DELETE] /api/v1/visit-questions/{question_id}
- 설명: 진료 준비 질문을 삭제합니다.
- Response Body (204): 없음
- 에러:
  - `NOT_FOUND` (404): 없는 질문이거나 다른 회원의 질문
<!-- 재경 END -->

## 7-F. 내 정보 수정 · 회원탈퇴 (2차)

<!-- 재경 START -->

담당: 재경 · 관련 요구사항: REQ-USER-009, REQ-USER-011 · 관련 화면: E-1 마이페이지(내 정보 탭) · 관련 테이블: `users`, `refresh_tokens`, `document_pages`

### [GET] /api/v1/users/me/profile-image
- 설명: 로그인 회원의 프로필 이미지를 바이너리(`image/jpeg` 또는 `image/png`)로 반환합니다. 비공개 저장소(SSE-S3)를 직접 열지 않고 인증 API를 통해 조회합니다.
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-USER-009
- 관련 화면: E-1 마이페이지(내 정보 탭)
- 관련 테이블: `users`
- Response Body (200): 이미지 바이너리 (`Content-Type: image/jpeg` 또는 `image/png`)
- 에러:
  - `NOT_FOUND` (404): 등록된 프로필 이미지가 없거나 파일을 찾을 수 없을 때

### [PATCH] /api/v1/users/me
- 설명: 로그인 회원의 닉네임(2~10자, 중복 불가)과 프로필 이미지(JPG/PNG, 5MB 이하)를 수정합니다. 이름·생년월일·성별·이메일은 수정할 수 없습니다.
- 인증: 필요 (`get_request_user`, 추가 정보 입력 전이면 403 `PROFILE_REQUIRED`)
- 관련 요구사항: REQ-USER-009
- 관련 화면: E-1 마이페이지(내 정보 탭)
- 관련 테이블: `users`
- Request Body (`multipart/form-data`):
  - `nickname` (선택, string): 앞뒤 공백 제거 후 2~10자
  - `profile_image` (선택, file): `jpg` 또는 `png`, 최대 5MB (업로드 시 EXIF 메타데이터 제거 후 저장)
  - `remove_profile_image` (선택, boolean, 기본 `false`): `true`면 기존 프로필 이미지를 삭제하고 기본 이미지(`null`)로 되돌림
- Response Body (200): `GET /api/v1/users/me`와 동일한 형식 (`profile_image_url`은 캐시 갱신용 버전 쿼리 포함)
  ```json
  {
    "user_id": 17,
    "nickname": "새닉네임",
    "email": "user@example.com",
    "name": "김다올",
    "birth_date": "1995-05-05",
    "gender": "female",
    "profile_image_url": "/api/v1/users/me/profile-image?v=a1b2c3d4e5f6",
    "is_profile_completed": true,
    "created_at": "2026-12-01T10:00:00+09:00"
  }
  ```
- 에러:
  - `VALIDATION_ERROR` (422): 닉네임 2~10자 위반(`fields.nickname`)
  - `INVALID_FILE` (422): 손상되었거나 픽셀 상한을 초과한 이미지 파일
  - `NICKNAME_ALREADY_EXISTS` (409): 이미 다른 회원이 사용 중인 닉네임
  - `FILE_TOO_LARGE` (413): 프로필 이미지 5MB 초과
  - `UNSUPPORTED_FILE_TYPE` (415): `jpg`, `png` 외 파일 형식
  - `DEMO_NOT_ALLOWED`(403): 데모 회원이 `profile_image`를 보냄

### [DELETE] /api/v1/users/me
- 설명: 카카오 앱 연결을 끊고 계정을 즉시 비활성화(`withdrawn`)하며, 리프레시 토큰과 쿠키를 모두 무효화합니다.
- 인증: 필요 (`get_logged_in_user`, 1-1 `PROFILE_REQUIRED` 예외. 2차 파트너 간단 가입 회원은 추가 정보 입력 전이라도 탈퇴할 수 있음)
- 관련 요구사항: REQ-USER-011, REQ-NOTI-006
- 관련 화면: E-1 마이페이지(내 정보 탭 → 회원탈퇴 확인 팝업), E-5 파트너 화면(`회원탈퇴`)
- 관련 테이블: `users`, `refresh_tokens`, `document_pages`, `partner_links`
- Request Body: 없음
- Response Body (204): 없음 (`Set-Cookie`로 `refresh_token` 쿠키 삭제)
- 에러:
  - `EXTERNAL_API_ERROR` (502): 카카오 연결 해제 API 호출 실패 또는 `KAKAO_ADMIN_KEY` 설정이 없을 때
- 비고:
  - 1차에서는 카카오 토큰을 저장하지 않으므로 `KAKAO_ADMIN_KEY`로 연결을 끊습니다(추후 토큰 저장 시 `Bearer` 우선 호출 후 만료 시 Admin Key 폴백).
  - 카카오 연결 끊기를 먼저 수행한 뒤 DB 상태를 변경합니다. 카카오 호출 실패(502) 시 탈퇴는 진행되지 않으며 화면에는 `"잠시 후 다시 시도해 주세요"`를 안내합니다.
  - 탈퇴 즉시 `users.status = 'withdrawn'`, `users.withdrawn_at = 현재 시각`으로 전환되어 기존 액세스·리프레시 토큰으로 모든 API 접근이 차단됩니다.
  - 탈퇴 후 30일 동안은 같은 카카오 계정으로 재가입할 수 없습니다(`POST /api/v1/auth/kakao`에서 `403 REJOIN_RESTRICTED`).
  - (2차, NOTI-006) 탈퇴하면 그 회원이 회원 쪽이든 파트너 쪽이든 열린 파트너 연결(`invited`·`active`·`paused`)을 모두 `ended`로 바꿉니다(`ended_by` = 탈퇴한 회원, 초대 토큰 지움). 상대 화면에서도 연결이 사라지고 알림도 멈춥니다(#356 리뷰).
  - 10분 주기 정리 작업(`app/jobs/cleanup.py`의 `purge_withdrawn_users`)이 `withdrawn_at + 30일`이 지난 회원의 프로필·처방전 저장 파일과 `users` 행(CASCADE로 건강 프로필·처방·복약·챗봇 데이터 포함)을 영구 삭제합니다. 파일 삭제가 하나라도 실패하면 회원 행을 지우지 않고 다음 주기에 다시 시도합니다.

<!-- 재경 END -->

---

## 7-G. 알림 (2차)
<!-- 설아 START · 알림 -->
담당: 설아(REQ-NOTI-002·005·006) · 관련 테이블: `push_subscriptions`, `notifications`, `partner_links`, `intake_logs`, `daily_routines`

- 기본 규칙
  - 모든 엔드포인트는 인증이 필요합니다(`get_request_user`). 데모 회원(USER-014)도 쓸 수 있습니다.
  - 본인 복약 알림은 웹 푸시(NOTI-002)로 보냅니다. 카카오톡 '나에게 보내기'(NOTI-005)는 알림이 울리지 않아 기록용입니다(12/19 직접 시험).
  - 웹 푸시 키: 공개키는 프론트 빌드 환경변수 `VITE_VAPID_PUBLIC_KEY`로 넣고 API로 주지 않습니다. 서버는 `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`(연락처 `mailto:`)를 씁니다.
  - 알림 허용은 알림 설정 탭의 '알림 켜기'를 누를 때만 묻습니다. 켜져 있는지는 브라우저(`pushManager.getSubscription()`)로 확인하므로 조회 API는 없습니다.
  - 파트너 초대·연결 API(NOTI-006)는 아래 '파트너 미복용 알림' 공통 규칙을 따릅니다(12/22).

### [POST] /api/v1/push-subscriptions
- 설명: 이 기기의 웹 푸시 구독을 저장합니다(NOTI-002 '알림 켜기').
- Request Body: 브라우저 `PushSubscription.toJSON()` 모양 그대로
  ```json
  {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc...",
    "keys": { "p256dh": "BNc...", "auth": "tBH..." }
  }
  ```
- Response Body (201, 새로 저장 / 200, 같은 `endpoint`가 이미 있음):
  ```json
  { "push_subscription_id": 3, "created_at": "2026-12-20T09:00:00+09:00" }
  ```
- 비고:
  - 같은 `endpoint`가 있으면 새로 만들지 않고 키와 회원을 지금 회원으로 바꿉니다(같은 기기에서 다른 회원이 로그인해 켠 경우). 같은 새 `endpoint` 요청이 동시에 와도 행은 하나이고, 늦은 요청은 먼저 만든 행을 바꾸고 200을 돌려줍니다.
  - 푸시 호스트 허용 목록: 서버가 `endpoint`로 직접 요청을 보내므로 브라우저 푸시 서버만 받습니다(SSRF 막기). `fcm.googleapis.com`(크롬 계열), `updates.push.services.mozilla.com`(파이어폭스), `*.push.apple.com`(사파리·아이폰 홈 화면 앱), `*.notify.windows.com`(엣지). 기본 포트(443)만, 주소에 사용자 정보가 있으면 안 되고, 호스트 이름은 영문·숫자·하이픈만 씁니다(빈 칸·백슬래시·`%` 거절).
  - 에러: `VALIDATION_ERROR`(422) `endpoint`가 `https://`로 시작하지 않거나 허용 목록 밖 호스트이거나 500자를 넘음, `keys` 칸 없음. 응답은 공통 형식(1-1: `message`와 칸별 `fields`)이고, 화면은 "알림을 켜지 못했어요. 다시 시도해 주세요"를 고정 문구로 보여 줍니다(12/19)

### [DELETE] /api/v1/push-subscriptions?endpoint=
- 설명: 이 기기의 웹 푸시를 끕니다(알림 설정 탭 '알림 끄기', 로그아웃).
- Query: `endpoint` (필수, URL 인코딩)
- Response: 204
- 비고: 내 구독만 지웁니다. 없거나 다른 회원의 구독이면 아무것도 지우지 않고 똑같이 204를 돌려줍니다(구독이 있는지 알려 주지 않음).

### [내부] send_dose_pushes()
- 설명: arq 워커가 1분마다 실행해 복용 시각이 된 회차에 웹 푸시를 보냅니다(NOTI-002).
- 고르는 회차
  - `intake_logs.scheduled_time`(4-10)이 지금(KST)부터 10분 전 사이이고, 날짜가 그 회원의 `routine_today()`인 회차. 워커가 10분 넘게 멈췄던 회차는 보내지 않습니다.
  - 그 회차에 아직 체크하지 않은 약(`pending`)이 1개 이상. 필요시 약 기록은 `scheduled_time`이 NULL이라 빠집니다(MED-008).
  - 그날 취침 시각(USER-013) 이후 회차는 뺍니다.
  - 구독(`push_subscriptions`)이 없는 회원은 뺍니다.
- 보내기
  1. `notifications`에 (`user_id`, `subject_user_id` = 본인, `type = dose`, `channel = web_push`, `log_date`, `scheduled_time`) 행을 먼저 넣습니다. unique에 걸리면 이미 보낸 회차라 건너뜁니다(워커가 여러 번 돌아도 한 번만).
  2. 그 회원의 모든 구독에 보냅니다. 내용: `title` "다올", `body` "19:30 약 드실 시간이에요 (2개)"(잠금 화면에 보이므로 약 이름 없음), `url` 홈 + 해당 회차 펼침(`/?date=YYYY-MM-DD&time=HH:MM`. 홈이 `time`과 같은 시각, 없으면 30분 안에서 가장 가까운 칸을 펼치고, 맞는 칸이 없으면 첫 안 먹은 칸을 엶).
  3. 하나라도 성공하면 `sent_at`을 적고, 모두 실패하면 `fail_reason`(`api_error`)을 적습니다. 404·410 응답을 받은 구독은 지웁니다. 허용 목록 밖 `endpoint`(목록을 넣기 전에 저장된 행)는 보내지 않고 지웁니다.
- 테스트에서는 실제 푸시 서버를 부르지 않고 가짜 보내기 함수를 씁니다(AGENTS.md 5장).
- 구현: `app/jobs/`에 작업, `app/worker.py`의 cron에 등록. 보내기는 `pywebpush`.

### 파트너 미복용 알림 (NOTI-006) 공통

- 흐름: 회원이 알림 설정 탭 [파트너 초대] → 카카오 추가 동의(`talk_message`·`friends`) → `POST /kakao-consents` → `POST /partner-invites`로 24시간 링크 → 파트너가 링크(`/partner/invite/{token}`)로 카카오 로그인(`scope=friends`, 기존 `POST /auth/kakao` 그대로) → `POST /partner-invites/{token}/accept` → 연결. 복용 시각 30분 뒤에도 미체크면 워커가 회원 토큰 '친구에게 보내기'로 파트너에게 보냅니다(`[내부] send_partner_alerts()`).
- 카카오 추가 동의는 로그인과 같은 콜백 주소(`KAKAO_REDIRECT_URI`)로 돌아옵니다. 화면은 로그인 때 저장하는 `state`에 목적(로그인 / 추가 동의 / 파트너 초대 토큰)을 같이 저장해 콜백에서 나눕니다.
- 파트너는 추가 정보 입력 전 회원(`is_profile_completed = false`)일 수 있어서 파트너 쪽에서 부르는 세 API(`POST /partner-invites/{token}/accept`, `GET /partner-links/me`, `DELETE /partner-links/{id}`)는 `get_logged_in_user`를 씁니다(1-1 `PROFILE_REQUIRED` 예외 목록에 더함, 8장 7번 민정 리뷰 요청). 나머지는 `get_request_user`입니다.
- 데모 회원(USER-014)은 카카오 토큰이 없어 초대·수락을 할 수 없습니다(`DEMO_NOT_ALLOWED` 403). 화면은 [파트너 초대] 대신 "카카오로 가입한 회원만 쓸 수 있어요"를 보여 줍니다.
- 회원 카카오 토큰은 `users.kakao_access_token`·`kakao_refresh_token`에 `encrypt_text()`로 저장합니다. 토큰·친구 uuid·카카오 응답 본문은 로그에 남기지 않고 에러 종류 이름만 남깁니다.
- 연결 상태(`partner_links.status`): `invited`(링크 발급) → `active`(수락) ↔ `paused`(회원 토큰 갱신 실패·동의 철회) → `ended`(누군가 끊음 / 초대를 새로 만들어 옛 초대가 끝남). 회원당 `invited`·`active`·`paused` 행은 1개(파트너 1명). 한 파트너가 여러 회원을 챙길 수는 있습니다.

#### 이 섹션에서 추가하는 에러 코드

| code | HTTP | 언제 | 화면 처리 |
| --- | --- | --- | --- |
| `KAKAO_SCOPE_MISSING` | 422 | 추가 동의에서 `talk_message`·`friends` 중 하나라도 빠짐 | "카카오톡 메시지 전송과 친구 목록 제공에 모두 동의해야 파트너를 초대할 수 있어요" |
| `KAKAO_ACCOUNT_MISMATCH` | 409 | 추가 동의한 카카오 계정이 로그인한 회원과 다름 | "로그인한 카카오 계정으로 동의해 주세요" |
| `KAKAO_CONSENT_REQUIRED` | 409 | 카카오 추가 동의(토큰) 없이 초대를 만들려 함 | 카카오 추가 동의 화면으로 보냄 |
| `PARTNER_ALREADY_LINKED` | 409 | 이미 연결된(`active`·`paused`) 파트너가 있는데 초대를 만들려 함 | "이미 연결된 파트너가 있어요. 연결을 끊은 뒤 다시 초대해 주세요" |
| `INVITE_EXPIRED` | 410 | 초대 토큰이 없거나 만료·사용됨 | "초대가 만료되었어요. 다시 초대를 요청해 주세요" |
| `INVITE_SELF` | 422 | 회원이 자기 초대 링크를 수락 | "내가 만든 초대 링크예요. 파트너에게 보내 주세요" |
| `NOT_KAKAO_FRIEND` | 409 | 회원의 카카오톡 친구 목록에 파트너가 없음(친구가 아님, 파트너가 친구 목록 동의를 안 함, 숨김·차단, 프로필 비공개) | "카카오톡 친구여야 파트너로 연결할 수 있어요" |

카카오 서버 장애·시간 초과는 4장과 같은 `EXTERNAL_API_ERROR`(502)입니다. 카카오 인가 코드가 잘못된 경우는 `KAKAO_AUTH_FAILED`가 401이라 화면이 토큰 재발급으로 오해하므로 이 섹션에서는 `VALIDATION_ERROR`(422, `fields.code`)로 돌려줍니다.

### [POST] /api/v1/kakao-consents
- 설명: 카카오 추가 동의 뒤 받은 인가 코드로 회원 카카오 토큰을 저장합니다(NOTI-006 초대 전, '잠시 꺼짐'에서 [다시 켜기]).
- Request Body: `{ "code": "카카오 인가 코드" }`
- Response: 204
- 처리
  1. 인가 코드를 토큰으로 바꾸고(`KAKAO_REDIRECT_URI` 같음), 그 토큰의 카카오 회원번호가 로그인한 회원의 `kakao_id`와 다르면 `KAKAO_ACCOUNT_MISMATCH`.
  2. 토큰 응답의 `scope`(공백으로 나눔)에 `talk_message`·`friends`가 둘 다 없으면 `KAKAO_SCOPE_MISSING`. 토큰은 저장하지 않습니다.
  3. 액세스·리프레시 토큰과 만료 시각을 암호화해 저장하고, `user_consents`에 `kakao_message = true`를 남깁니다.
  4. `paused` 연결이 있으면 회원 토큰으로 친구 목록을 다시 불러 파트너가 아직 친구인지 확인하고 `active`로 돌립니다. 친구가 아니면 `paused` 그대로 두고 204(화면은 `GET /partner-links/me`로 다시 확인).

### [POST] /api/v1/partner-invites
- 설명: 파트너 초대 링크를 만듭니다. 회원의 '파트너에게 미복용 알림 보내기' 동의를 같이 받습니다.
- Request Body: `{ "agree_partner_share": true }` (`false`면 `VALIDATION_ERROR`, `fields.agree_partner_share` "동의해야 파트너를 초대할 수 있어요")
- Response Body (201):
  ```json
  { "partner_link_id": 7, "invite_url": "https://daol.site/partner/invite/3f9a...", "invite_expires_at": "2026-12-23T15:00:00+09:00" }
  ```
- 비고:
  - 카카오 토큰이 없으면 `KAKAO_CONSENT_REQUIRED`, `active`·`paused` 연결이 있으면 `PARTNER_ALREADY_LINKED`.
  - `invited` 행이 있으면 새 행을 만들지 않고 토큰과 만료 시각(지금 + 24시간)만 바꿉니다(옛 링크는 바로 못 씀).
  - 토큰은 `secrets.token_hex(16)`(32자). `invite_url`의 앞부분은 설정 `FRONTEND_BASE_URL`입니다.
  - `user_consents`에 `partner_share = true`를 남깁니다.

### [GET] /api/v1/partner-invites/{token}
- 설명: 초대 화면에서 누가 초대했는지 보여 줍니다. **인증 없음**(파트너는 아직 로그인 전).
- Response Body (200): `{ "member_nickname": "다올엄마", "invite_expires_at": "2026-12-23T15:00:00+09:00" }`
- 비고: 32자 무작위 토큰이라 닉네임만 보여 줍니다(이름·건강 정보 없음). 없거나 `invited`가 아니거나 만료면 `INVITE_EXPIRED`(410).

### [POST] /api/v1/partner-invites/{token}/accept
- 설명: 파트너가 초대를 수락해 연결합니다(USER-002 [파트너 간단 가입]). 인증: `get_logged_in_user`.
- Request Body: `{ "agree_terms": true, "agree_privacy": true, "agree_partner_receive": true }` (하나라도 `false`면 `VALIDATION_ERROR`, 칸별 "동의해야 파트너로 연결할 수 있어요")
- Response Body (200): `{ "partner_link_id": 7, "member_nickname": "다올엄마" }`
- 처리
  1. 연결 행을 잠그고(`select_for_update`) `invited`·만료 전인지 확인(`INVITE_EXPIRED`). 초대한 회원 본인이면 `INVITE_SELF`, 데모 회원이면 `DEMO_NOT_ALLOWED`.
  2. 회원 토큰으로 카카오톡 친구 목록(100명씩 끝까지)을 불러 `id`(회원번호)가 파트너 `kakao_id`와 같은 친구를 찾습니다(`allowed_msg`는 카카오가 더 이상 쓰지 않는 칸이라 보지 않음). 친구 목록 응답은 카카오가 10분 동안 캐시하므로 방금 동의한 파트너가 안 보일 수 있습니다. 없으면 `NOT_KAKAO_FRIEND`(연결 행은 `invited` 그대로). 회원 토큰을 쓸 수 없으면 `KAKAO_CONSENT_REQUIRED`(화면: "초대한 분께 다시 초대를 요청해 주세요").
  3. `status = active`, `partner_user_id`, `partner_kakao_uuid`, `accepted_at`, `invite_token = NULL`.
  4. 파트너의 `user_consents`에 `terms`·`privacy`·`partner_receive = true`. 파트너가 새 회원(`signup_type = general`, 추가 정보 입력 전)이면 `signup_type = partner`로 바꿉니다. 이미 일반 회원이면 그대로 둡니다.

### [GET] /api/v1/partner-links/me
- 설명: 알림 설정 탭(회원 쪽)과 파트너 화면(파트너 쪽)에서 연결 상태를 봅니다. 인증: `get_logged_in_user`.
- Response Body (200):
  ```json
  {
    "as_member": { "partner_link_id": 7, "status": "active", "partner_nickname": "딸", "invite_url": null, "invite_expires_at": null, "paused_reason": null },
    "as_partner": [ { "partner_link_id": 9, "member_nickname": "다올엄마" } ],
    "kakao_consented": true
  }
  ```
- 비고: `as_member`는 `invited`·`active`·`paused` 행이 없으면 `null`(만료된 `invited`도 `null`). `invite_url`은 `invited`일 때만. `paused_reason`은 `token_expired` / `consent_withdrawn`이고, 화면은 "파트너 알림이 잠시 꺼졌어요" + [다시 켜기]를 보여 줍니다. `as_partner`는 내가 파트너인 `active`·`paused` 연결(상태는 보여 주지 않음). `kakao_consented`는 회원 카카오 토큰이 저장돼 있는지.

### [DELETE] /api/v1/partner-links/{partner_link_id}
- 설명: 연결을 끊습니다(회원·파트너 모두). 초대 중이면 초대를 취소합니다. 인증: `get_logged_in_user`.
- Response: 204
- 비고: `status = ended`, `ended_at`, `ended_by`, `invite_token = NULL`. 내가 회원도 파트너도 아닌 연결이거나 이미 `ended`면 `NOT_FOUND`(404). 끊은 뒤 다음 분부터 워커가 보내지 않습니다.

### [내부] send_partner_alerts()
- 설명: arq 워커가 1분마다(매분 30초, 웹 푸시와 겹치지 않게) 실행해 파트너에게 미복용·체크 알림을 보냅니다(NOTI-006). VAPID 키와 상관없는 따로 된 cron입니다. 체크 알림을 먼저 보내고, 한 실행에서 연결이 잠시 꺼지면 그 연결의 남은 알림은 보내지 않습니다.
- 미복용 알림(`type = partner_missed`, `channel = kakao`)
  - 회원·파트너 모두 `users.status = active`인 `active` 연결만, 회원 `partner_share`·파트너 `partner_receive` 동의가 `true`일 때만.
  - 복용 시각(`dose_datetime()`) + 30분(`wait_minutes`)이 지금부터 10분 전 사이이고, 그 날짜가 회원의 `routine_today()`이며, 그 회차에 `pending`이 1개 이상. 필요시 약(`scheduled_time` NULL) 제외. **알림 시각(복용 + 30분)**이 그날 취침 시각 뒤면 보내지 않습니다.
  - 문구: "{회원 닉네임}님이 아직 {아침·점심·저녁·자기 전} 약을 체크하지 않았어요. 한번 챙겨 주세요." 시간대는 복용 시각에 가장 가까운 그날 끼니·취침 시각으로 정하고(예: 기본 일과 22:00 → 자기 전) 약 이름은 넣지 않습니다. 메시지 버튼 링크는 `FRONTEND_BASE_URL/partner`.
- 체크 알림(`type = partner_checked`)
  - `partner_missed`를 보낸(`sent_at` 있음) 회차의 약이 **모두 `taken`**이고, 아직 그 회원의 같은 `routine_today()`일 때 한 번. 조회 때 지난 `pending`이 `missed`로 바뀌므로(4장) 'pending 없음'으로 보지 않습니다.
  - 문구: "{회원 닉네임}님이 약을 체크했어요."
- 보내기
  1. `notifications`에 (`user_id` = 파트너, `subject_user_id` = 회원, `type`, `channel = kakao`, `log_date`, `scheduled_time`, `partner_link_id`) 행을 먼저 넣고, unique에 걸리면 건너뜁니다.
  2. 회원 액세스 토큰이 만료 5분 전이면 갱신해 다시 저장합니다(응답에 리프레시 토큰이 없으면 옛 값 유지). 카카오 '친구에게 보내기'(`receiver_uuids = [partner_kakao_uuid]`, 기본 텍스트 템플릿)로 보내고, 응답의 `successful_receiver_uuids`에 uuid가 있어야 성공으로 봅니다. 받는 사람이 한 명이라 실패는 200 + `failure_info`가 아니라 에러 응답(카카오 에러 코드)으로 올 수 있어 두 경우를 모두 실패로 처리합니다.
  3. 성공하면 `sent_at`. 실패하면 `fail_reason`: 토큰 갱신 실패·-401 → `token_expired`, -402(동의 없음) → `consent_withdrawn`이고 이 둘은 연결을 `paused`로 바꿉니다. 그 밖은 `api_error`(연결 그대로).
- 카카오 앱이 심사 전이라 팀멤버끼리만, 앱 전체 하루 30건까지 보낼 수 있습니다(회차당 최대 2건).
- 메시지 링크(`FRONTEND_BASE_URL/partner`)가 열리려면 카카오 콘솔 [제품 링크 관리] > [웹 도메인]에 그 도메인이 등록돼 있어야 합니다(12/22 시험). 첫 번째로 등록한 도메인이 말풍선 아래 앱 이름 링크의 기본값입니다.
- 파트너가 카카오의 '이 서비스의 친구 목록에 나를 보여주기'를 끄면 메시지를 받지 않습니다. 이 실패는 `api_error`로 남기고 연결은 그대로 둡니다(다시 켜면 이어서 받음).
- 테스트에서는 카카오를 부르지 않고 가짜 클라이언트를 씁니다(AGENTS.md 5장).

<!-- 설아 END -->

---

## 7-H. 포인트 · 꽃 상점 (2차)
<!-- 설아 START · 포인트 상점 -->
담당: 설아(REQ-MED-022·023) · 관련 화면: A-2 홈 헤더(`상점`·`포인트`), A-5 꽃 상점, A-6 포인트 내역, A-3 내 화단 · 관련 테이블: `flower_types`, `garden_profiles`, `point_logs`, `user_items`, `daily_flowers`

- 기본 규칙
  - 모든 엔드포인트는 인증이 필요합니다(`get_request_user`). 데모 회원(USER-014)도 쓸 수 있습니다.
  - 포인트는 앱 안의 꽃 상점에서만 씁니다. 현금·상품권 교환, 돈으로 포인트 사기는 없습니다(NFR-018).
  - '오늘'은 회원 일과 기준(`routine_today()`, 4-10)입니다.
  - `garden_profiles`는 회원 행을 잠근 상태에서 없으면 만듭니다(기존 회원은 첫 꽃·첫 구매·다음 꽃 고르기 때 생김). 조회 API는 행이 없으면 만들지 않고 잔액 `0`, 다음 꽃 `null`로 답합니다.
  - 데모 회원(USER-014)은 둘러보기를 만들 때 500P를 받습니다(`demo_grant`, 시연에서 씨앗 3종을 모두 사 볼 수 있게, REQ-MED-022 비고). 데모 견본의 지난 날 꽃은 지난 날짜라 0P입니다.
  - 상품(`flower_types`)은 마이그레이션에서 넣습니다(데모데이 범위, REQ-MED-023 비고).

    | code | 이름 | 가격 | 조건 |
    | --- | --- | --- | --- |
    | `daisy` | 데이지 | 없음(기본 꽃, `is_default`) | 처음부터 가짐 |
    | `tulip` | 튤립 | 100P | |
    | `sunflower` | 해바라기 | 200P | |
    | `poinsettia` | 포인세티아 | 200P | 11월 판매 예고, 12/1~12/31 한정 판매 |
    | `pine_bonsai` | 소나무 분재 | 1000P | 연속 기록 7일(`unlock_streak_days`), 꾸미기 공간 10칸 |

- 에러 코드

  | code | HTTP | 언제 | 화면 처리 |
  | --- | --- | --- | --- |
  | `POINTS_NOT_ENOUGH` | 409 | 잔액이 가격보다 적음 | "포인트가 모자라요" + 목록 다시 불러오기 |
  | `ITEM_ALREADY_OWNED` | 409 | 이미 산 상품을 다시 삼 | "이미 가진 꽃이에요" + 목록 다시 불러오기 |
  | `ITEM_NOT_AVAILABLE` | 409 | 계절 기간 밖이거나 해금 조건을 못 채움 | "지금은 살 수 없는 상품이에요" + 목록 다시 불러오기 |

### [내부] 꽃 포인트 (judge_flower() 안에서)
- 설명: 꽃이 피고 질 때 포인트를 같이 움직입니다(REQ-MED-017·022). `[내부] judge_flower()`(4장, 재경)가 꽃 행을 만들거나 지우는 자리에서 부릅니다. 꽃을 피우고 지우는 곳이 이 함수 하나라서 복용 체크·처방 등록·시간표 다시 계산·일과 변경·처방 삭제(4-11)에서 모두 같은 규칙이 됩니다.
- `judge_flower()`는 `today: date` 인자를 새로 받습니다. 부르는 쪽은 이미 가진 '오늘'을 넘깁니다(일과 변경은 바꾸기 전 일과의 오늘, 4-10). 함수 안에서 시계를 읽지 않습니다. → 4장 시그니처 반영은 민정·재경 확인 뒤(8장 6번)
- 꽃이 필 때(행을 새로 만들 때)
  1. 꽃 종류: `garden_profiles.next_flower_type_id`(없으면 기본 꽃, `NULL`)를 `daily_flowers.flower_type_id`에 적습니다. 이미 핀 꽃은 '다음에 키울 꽃'을 바꿔도 그대로입니다.
  2. `log_date == today`이면 `points_awarded = 5`, 잔액 +5, `point_logs`(`flower_complete`, `+5`, `log_date`, `daily_flower_id`)를 남깁니다.
  3. 지난 날짜(오늘−3일 ~ 어제) 수정으로 핀 꽃은 `points_awarded = 0`이고 내역을 남기지 않습니다(REQ-MED-017 예외).
  4. 이미 핀 꽃을 다시 판정하면 아무것도 바꾸지 않습니다(두 번 눌러도 한 번만).
- 꽃이 질 때(행을 지울 때)
  1. 그 꽃의 `points_awarded`가 0보다 크면 그만큼 빼고 `point_logs`(`flower_cancel`, `-5`)를 남깁니다. 0이면 내역도 없습니다.
  2. 잔액은 0보다 작아질 수 있습니다. 받은 포인트를 쓴 뒤 체크를 풀었다 다시 해서 또 받는 일을 막기 위함입니다. 화면은 음수를 그대로 보여 주고, 구매만 막힙니다.
  3. 행이 지워져도 내역은 남습니다(`point_logs.daily_flower_id`는 `SET NULL`, 날짜는 `point_logs.log_date`).
- 받아들이는 규칙: 지난 날 체크를 풀었다가 다시 하면 그날 5P는 돌아오지 않습니다(다시 필 때는 지난 날짜라 0P). 쉼표(3차, MED-024) 날은 꽃 행을 만들지 않으므로 포인트도 없습니다.
- 연속 기록 보너스(7일·30일, `streak_bonus`)는 이번에 구현하지 않고 계획만 남깁니다(12/23 팀장 결정). 지금은 `streak_bonus` 내역이 생기지 않습니다. 계획은 REQ-MED-018 비고에 있습니다.

### [GET] /api/v1/points/me
- 설명: 지금 포인트와 적립·사용 내역입니다(A-6).
- 관련 요구사항: REQ-MED-022
- Response Body (200):
  ```json
  {
    "point_balance": 210,
    "logs": [
      { "point_log_id": 41, "date": "2026-12-21", "reason": "shop_purchase", "amount": -100, "balance_after": 210, "item_name": "튤립" },
      { "point_log_id": 40, "date": "2026-12-20", "reason": "flower_complete", "amount": 5, "balance_after": 310, "item_name": null }
    ]
  }
  ```
  - `logs`: 최근 순(`created_at`, `point_log_id` 내림차순) 50개. 더 보기는 3차입니다.
  - `reason`: `flower_complete`(꽃 완성) / `flower_cancel`(꽃 취소) / `streak_bonus`(연속 보너스) / `shop_purchase`(상점 구매) / `demo_grant`(둘러보기 시작 포인트). 화면 문구는 프론트가 가집니다.
  - `date`: `point_logs.log_date`. `item_name`: 구매일 때만 상품 이름.
- 에러: 1장 공통(401, 403 `PROFILE_REQUIRED`)

### [GET] /api/v1/shop/items
- 설명: 꽃 상점 상품과 내 잔액, 다음에 키울 꽃입니다(A-5).
- 관련 요구사항: REQ-MED-023
- Response Body (200):
  ```json
  {
    "point_balance": 150,
    "next_flower_type_id": null,
    "items": [
      { "flower_type_id": 1, "code": "daisy", "name": "데이지", "image_path": "/flowers/daisy.svg", "price_points": null, "is_default": true, "owned": true, "purchasable": false, "points_short": 0, "lock_reason": null },
      { "flower_type_id": 3, "code": "sunflower", "name": "해바라기", "image_path": "/flowers/sunflower.svg", "price_points": 200, "is_default": false, "owned": false, "purchasable": false, "points_short": 50, "lock_reason": null },
      { "flower_type_id": 5, "code": "pine_bonsai", "name": "소나무 분재", "image_path": "/flowers/pine_bonsai.svg", "price_points": 1000, "is_default": false, "owned": false, "purchasable": false, "points_short": 850, "lock_reason": "연속 기록 7일을 채우면 살 수 있어요" }
    ]
  }
  ```
  - 계절 한정 상품은 오늘이 `available_from` ~ `available_to` 안일 때 목록에 나옵니다. 포인세티아는 판매 직전 11월에도 목록에 표시하며 `purchasable=false`, `lock_reason="12월 판매 예정"`으로 응답합니다. 이때 구매 요청은 409 `ITEM_NOT_AVAILABLE`입니다. 이미 산 상품은 기간이 지나도 나옵니다(다음에 키울 꽃으로 고를 수 있게).
  - `owned`: 기본 꽃이거나 `user_items`에 있음. `points_short`: 가격 − 잔액(0 이상). `purchasable`: 안 가졌고, 잠금이 없고, `points_short = 0`.
  - `lock_reason`: 판매 예정이거나 해금 조건을 못 채웠을 때 화면에 보일 문장. `unlock_streak_days`가 있는 상품(소나무 분재)은 연속 기록과 상관없이 늘 잠겨 있습니다. 연속 기록 해금은 구현하지 않고 계획만 남깁니다(12/23 팀장 결정, REQ-MED-018 비고). 상점 화면은 이 문장 대신 분재를 연속 10일로 안내하고, 서버에 없는 난초(연속 5일)도 화면에만 보여 줍니다(시연용, 와이어프레임 A-5).
  - 순서: 기본 꽃 → 가격 오름차순 → `flower_type_id`.

### [POST] /api/v1/shop/items/{flower_type_id}/purchase
- 설명: 포인트로 상품을 삽니다(A-5 구매 확인 팝업의 [살게요]).
- Request Body: 없음
- Response Body (201):
  ```json
  { "user_item_id": 12, "flower_type_id": 2, "point_balance": 50 }
  ```
- 처리 순서(한 트랜잭션, 이 API가 커밋)
  1. 회원 행을 잠급니다(두 번 눌러도 한 번만 빠지게, 꽃 포인트와 같은 순서).
  2. 상품이 없으면 `NOT_FOUND`(404). 기본 꽃·이미 산 상품이면 `ITEM_ALREADY_OWNED`, 기간 밖·잠금이면 `ITEM_NOT_AVAILABLE`, 잔액 < 가격이면 `POINTS_NOT_ENOUGH`(모두 409).
  3. `user_items` 행, 잔액 −가격, `point_logs`(`shop_purchase`, `log_date` = 오늘, `user_item_id`)를 남깁니다.
- 비고: 산 꽃을 바로 '다음에 키울 꽃'으로 바꾸지는 않습니다. 화면이 구매 뒤 [다음에 키우기]를 보여 줍니다. `user_items (user_id, flower_type_id)` unique가 마지막 방어선입니다.

### [PUT] /api/v1/gardens/me/next-flower
- 설명: '다음에 키울 꽃'을 고릅니다. 다음에 피는 꽃부터 이 꽃입니다(REQ-MED-023).
- Request Body: `{ "flower_type_id": 2 }` (기본 꽃으로 되돌리려면 기본 꽃 id 또는 `null`)
- Response Body (200): `{ "next_flower_type_id": 2 }` (기본 꽃이면 `null`로 저장·응답)
- 에러: `VALIDATION_ERROR`(422) 없는 상품이거나 가지지 않은 상품 → `fields.flower_type_id` "가진 꽃만 고를 수 있어요"
- 비고: 꾸미기 공간 상품(`size_cells > 1`, 소나무 분재)은 날짜 칸에 피는 꽃이 아니라 고를 수 없습니다(422). 꾸미기 공간에 놓기(`user_items.placed_month`·`slot_index`, MED-019)는 3차입니다.

<!-- 설아 END -->

---

### 관리자 최근 서버 로그 조회
- `GET /api/v1/admin/server-logs`
- 권한: 로그인 + 추가 정보 입력 완료 + `config.ADMIN_USER_IDS` 포함 회원
- Query Parameters
  - `limit`: `1..1000` (기본 `50`)
  - `level`: `INFO` | `WARNING` | `ERROR` (선택)
  - `logger_name`: `daol.access` | `daol.error` | `daol.worker` (선택)
  - `status_code`: `100..599` (선택)
- Response `200`
  ```json
  {
    "items": [
      {
        "id": 1,
        "level": "ERROR",
        "logger_name": "daol.worker",
        "method": "JOB",
        "path": "generate_guide/12",
        "status_code": 500,
        "latency_ms": null,
        "error_type": "RuntimeError",
        "at": null,
        "app_at": null,
        "user_id": 1,
        "created_at": "2026-12-28T13:30:00+09:00"
      }
    ]
  }
  ```

## 8. 팀 확인 요청

| No | 내용 | 확인할 사람 |
| --- | --- | --- |
| 1 | ✅ 공통 규칙(1번) 확정: 에러 코드 목록, 상태 조회 간격(2초), 토큰 만료 시간(액세스 30분 / 리프레시 14일)(11/20) | 민정 |
| 2 | ✅ 추가 정보 미입력·필수 약관 미동의는 `PROFILE_REQUIRED`(403)로 처리하고, 예외 API를 1-1에 적었습니다(11/20) | 민정 |
| 3 | 개발 중에는 FastAPI Swagger(`/docs`)와 이 문서를 대조하고, 기능이 끝나면 문서를 최신 상태로 맞춥니다 | 전원 |
| 4 | ✅ 처방 직접 입력(MED-001)은 2차에서 1차(축소 유지)로 올립니다. OCR이 실패해도 시연을 이어 가고, OCR 없이 테스트 데이터를 만들기 위함입니다(11/20) | 전원 |
| 5 | ✅ 처방 저장은 `create_prescription()` 하나로 통일하고 민정님이 맡습니다. 약 검색은 `GET /drugs?q=`로 합치고 채민님이 맡습니다(11/20) | 민정 · 채민 |
| 6 | 포인트(7-H)를 위해 4장 `[내부] judge_flower()`에 `today: date` 인자를 더하고, 꽃을 만들 때·지울 때 7-H '꽃 포인트' 규칙을 부릅니다. 4장 시그니처·처리 순서 반영 부탁드립니다(12/21 설아) | 민정 · 재경 |
| 7 | 파트너 미복용 알림(7-G)의 파트너 쪽 API 3개(`POST /partner-invites/{token}/accept`, `GET /partner-links/me`, `DELETE /partner-links/{id}`)는 추가 정보 입력 전 파트너가 부르므로 `get_logged_in_user`를 씁니다. 1-1 `PROFILE_REQUIRED` 예외 목록과 `security.py` 주석에 설아가 더했고, 워커 cron(`app/worker.py`)에 `run_partner_alerts`를 한 줄 더합니다. 리뷰 부탁드립니다. (12/22 설아, 팀장 결정으로 담당 구역 밖을 고치고 리뷰 요청) | 민정 |

---

## 9. 변경 이력

| 날짜 | 작성자 | 내용 |
| --- | --- | --- |
| 2026-11-20 | 설아 | 초안 작성: 공통 규칙, 작성 양식, 예시, 1차 API 목록, 담당 배정 |
| 2026-11-20 | 설아 | API가 아닌 작업 분담 추가(3-1): 공공데이터 적재 → 유정, 프론트 배포 → 설아, 공통 테이블·백엔드 배포 → 민정 |
| 2026-11-20 | 설아 | AI 파트 기획 문서 v5 반영: 챗봇 담당을 유정으로 정정, AI API 이름·SSE 이벤트를 AI 문서 기준으로 변경, 처방 조회를 설아·복용 조건 확인을 채민으로 이동 |
| 2026-11-20 | 민정 | 공통 규칙 확정: 다른 회원 데이터는 `404`, 기본키는 `{대상}_id`, 토큰 액세스 30분 / 리프레시 14일 |
| 2026-11-20 | 민정 | 1-1 `PROFILE_REQUIRED`에 필수 약관 동의 포함, 예외 API 명시(`/auth/*`, `GET /users/me`, `POST /users/me/profile`) |
| 2026-11-20 | 민정 | 8번 1·2 확정 |
| 2026-11-20 | 설아 | 처방 직접 입력(MED-001) 1차 반영: `POST /prescriptions`, 내부 함수 `create_prescription()` 추가(민정), 확정 API는 이 함수를 호출하도록 변경 |
| 2026-11-20 | 설아 | 약 검색 통합: `/drugs/search?name=` → `/drugs?q=&limit=`(채민), 직접 입력 검색과 공용 |
| 2026-11-23 | 설아 | 5장 작성: `GET /home?date=`(`/home/today`에서 변경), `GET /prescriptions`, `GET /prescriptions/{prescription_id}`, `GET /prescription-items/{prescription_item_id}`(`/drugs/{drug_id}`에서 변경) + 내부 함수 `get_confirmed_prescription()`. `prescription_drug_id` → `prescription_item_id`. 3번 목록: 설아 담당 → 리뷰 요청, `/users/me`·건강 프로필 API 2개 구현 담당을 설아로 변경(명세는 4장) |
| 2026-11-23 | 설아 | 5장 관련 다른 섹션 반영: 4장 `/home/today` → `/home?date=`, 4-9 23·24 ✅, `validate_drug_input()`·`format_condition_label()` 공용 함수 / 6장 약 상세 경로, `PATCH /dose-conditions`·6-1·확정 API 이동 화면(홈), `DELETE /scans/{scan_id}` 추가, 페이지 순서·문서 종류 경고 답변 / 7장 7-1 `how_to_take` 조회 때 채우기, 설아 확인 항목 ✅ |
| 2026-11-23 | 설아 | 요구사항 정의서 교차 검증 반영: 7-1 실패 문구를 '가이드 생성이 지연되고 있어요'로 통일, 4장 `POST /prescriptions` 병원명·메모는 1차 화면에서 보내지 않음, 6장 같은 파일 감지·다른 처방전 섞임 안내 2차 |
| 2026-11-23 | 설아 | `PATCH /prescription-items` 1차 제외(채민님 의견): '복용 조건 확인 필요' 약은 약 상세(C-2)에서도 6장 `PATCH /dose-conditions`로 회차마다 고름. 3번 목록 28개, 4-9 23·24, 5장 약 상세 비고·에러 코드, 6장 관련 화면, 7-1 비고 수정 |
| 2026-11-23 | 설아 | 서버 도메인 `api.daol.site` 반영(daol.site 구매): 3-1 배포 두 행(Elastic IP·Let's Encrypt·rewrites 주소), 4-1 쿠키 행(Vercel → EC2 구간도 HTTPS)·Plan B 문구 |
| 2026-11-23 | 설아 | 채민님 리뷰 반영: `expired`·`DOCUMENT_EXPIRED` 문구를 '파일이 삭제됐어요. 다시 올려 주세요'로 통일(취소에도 맞게), `DELETE /scans` 비고에 정리 작업이 파일이 남은 `confirmed`·`expired` 문서도 지운다고 추가 |
| 2026-11-23 | 설아 | 유정님 리뷰 반영: 7-4 '복용 중인 약' 기준을 5-0(종료일이 오늘 이후)으로 통일, 5장 약 상세 `source_name`은 약마다 달라질 수 있다는 메모 추가 |
| 2026-11-23 | 설아 | 5장 약 상세 `source_name`을 `drugs.data_source`(`easy_drug` / `permit`)로 정하도록 수정, 기준일은 `data_fetched_at`(ERD `drugs`에 `data_source`·`source_updated_at`·`is_otc` 추가, 11/23 유정·민정) |
| 2026-11-23 | 설아 | 민정님 리뷰 반영: 4장에 `get_daily_intakes()` 이름·위치·커밋 규칙과 `schedule_check_items` 규칙 추가, `validate_drug_input(drug, *, index, manual)`를 `create_prescription()`이 직접 부르도록 정리, 문구 함수를 `format_condition_label()`(회차)·`format_condition_summary()`(약)로 나누고 `/intakes`·`/home`의 `as_needed_items`·`schedule_check_items` 칸을 `condition_summary`로 변경, 4-9 23·24와 `reason` 섞임 이유 문장 수정 |
| 2026-11-23 | 유정 | 7-7 검증 호출에서 `attempt_no`·`is_last_attempt` 제거(6장과 맞춤), 7-3 처방일 없을 때 등록일 표시 반영, pgvector 사용 반영 |
| 2026-11-20 | 유정 | 7-1 건강 프로필을 나중에 입력한 경우의 상단 문구 추가(4장 건강 프로필 비고 답변) |
| 2026-11-20 | 유정 | 7-7 커밋 위치 표현을 4장과 맞춤(커밋은 `create_prescription()`을 부른 API) |
| 2026-11-20 | 유정 | 7-7 시그니처를 `start_guide_generation(db, prescription_id, background_tasks)`로 변경(같은 트랜잭션에서 가이드 행 생성), 챗봇 검사 결과 저장 칸 `chat_messages.check_result` 반영 |
| 2026-11-20 | 유정 | 7장 민정님 리뷰 반영: 30초 초과는 조회 때도 `failed` 처리·다시 시도 때 `updated_at` 갱신, 가이드 행 없을 때 처리, `start_guide_generation(prescription_id, background_tasks)`·새 DB 세션, 응답 키 항상 포함, `used_default_profile` 기준, 챗봇 `streaming` 60초 규칙, fetch 스트림 안내 |
| 2026-11-20 | 유정 | 7장 검증 흐름 반영(채민님 코멘트): `easy_text` 코드 틀, `fallback` 문장 바꾸기 규칙, 생활습관 `kind="lifestyle"`·항목 빼기, 챗봇 `check_full()` 기록만 |
| 2026-11-20 | 유정 | 7장 리뷰 반영: `failed`·30초 기준 확정 표시, 가이드 `dose_times`는 조회 때 시간표 값으로 채움(채민님 제안), 생활습관 가이드 검증 확인 요청 추가 |
| 2026-11-20 | 민정 | 4번 섹션 작성: API 10개 + 내부 함수 `create_prescription()`·`recalculate_schedule()`, 영역 에러 코드, 리프레시 토큰 쿠키 규칙, 1차 ERD 대조(4-8 E1~E11). 3번 목록 민정 담당 → 리뷰 요청 |
| 2026-11-20 | 민정 | 6·7장 반영: 처방 입력을 6장 확정 API 모양으로 통일(ERD 매핑표), `background_tasks`·가이드 행 같은 트랜잭션, 복용 기록 생성 시점·재계산 함수, 6장 질문 답(4-9 19~22) |
| 2026-11-20 | 민정 | 공통 규칙 변경: 1-1 `fields` 형식, 1-3 SSE 표를 7-6 기준으로 수정, 1번 형식·목록 규칙에 예외(처방 입력 모양, `GET /drugs`) 추가 |
| 2026-11-20 | 민정 | 3-1에 개인정보 가리기 함수 `mask_text()`(채민) 추가(7장 요청) |
| 2026-11-23 | 민정 | 설아님 리뷰 반영(쿠키): 4-1 리프레시 토큰 쿠키 `SameSite=None` → `Lax`, Vercel rewrites로 퍼스트파티 쿠키·CORS credentials 제거, Plan B(`daol.site` / `api.daol.site`) 추가. 로그아웃 쿠키 삭제 헤더, 3-1 배포 두 행, 7-6 SSE 비고(프록시 테스트) 함께 수정 |
| 2026-11-23 | 민정 | 설아님 리뷰 반영(홈·처방): `GET /intakes` `schedule_check_items`에 회차별 `conditions` 추가(4-9 23), `POST /prescriptions` 저장 후 이동을 '홈'으로, 건강 프로필 팝업·필요시 토글·이름 그대로 저장 버튼·처방일 없을 때 등록일 표시 반영, 만 14세 미만 `VALIDATION_ERROR` 규칙 추가, 필요시 약 체크 1차 제외 확정, 4-8 E4(`talk_message` 1차 제외) 확정, 4-9 1·4·5·6·10·12·18 확정 |
| 2026-11-23 | 민정 | 리뷰 반영(설아·채민·유정): `GET /intakes` `schedule_check_items`에 약 단위 `reason`·`prescription_id` 추가, `timing_unknown`은 `conditions` 없이 안내 카드용으로 내려줌(4-9 23), 4-9 24(`PATCH /prescription-items`) 추가, 4-8 E2(2차)·E9(`rule / user`)·E10(`times_per_day` NULL 허용)·E11(`check_result` jsonb, 저장 형식) 확정, `create_prescription()` `parsed_by` 값·공통 검사(`is_oral`, 입력 범위) ERD v2에 맞춤 |
| 2026-11-20 | 유정 | 7장 가이드·챗봇 작성: API 6개 + 내부 함수 1개. 1차 축소안 반영(자동 재시도·다시 만들기·피드백·이전 대화는 2차), SSE 이벤트는 백엔드 합의 이름(`delta`·`text`·`physical/self_harm`)으로 작성 |
| 2026-11-21 | 채민 | 6장 4장 리뷰(PR #15) 반영: 4-9 답변 항목 ✅ 표시, 확정 처리 순서를 `create_prescription()`·커밋 위치에 맞춤, `GET /drugs`·매칭 후보 칸 이름을 ERD(`item_name`·`company`)로 변경, `recalculate_schedule()` 연결, `parsed_by` ERD 값 확인 요청 추가 |
| 2026-11-22 | 채민 | 6장 ERD v2(`daol_erd.dbml`) 대조 반영: 1차 LLM 복용법 해석 제외(`parsed_by` = `rule` / `user`), `pill_envelope`, 확정 Body `drug_name`(처방전 이름)·`raw_text`, `is_oral`, 입력 범위, `parse_document_v1`, 챗봇 기록 칸 제안 |
| 2026-11-25 | 채민 | 6장 PR #25 리뷰 반영: 확정 응답 예시 `reason`을 `timing_unknown`으로 수정(민정님), 6-2·`PATCH /scans` 비고에 '고친 용량을 읽을 수 없으면 `needs_check: true`' 예외와 `dose_per_time.edited` 추가(설아님) |
| 2026-11-26 | 유정 | 출처 칸 맞춤(ERD #41, 약 정보는 drugs 직접 조회): 7-1·7-6 예시의 약 출처 `rag_document_id` → `drug_id`, 7-1 비고에 출처 규칙 추가, 1-3 SSE 표 `sources` 예시와 6장 근거 대조 문장도 같게 맞춤(설아님 리뷰) |
| 2026-11-26 | 채민 | 6-2 확인 표시 규칙 추가: 정·캡슐·포 1회 용량 0.25 미만이면 `needs_check: true`(OCR·고친 용량), `is_oral: false` 줄은 `dosage.needs_confirm: false` |
| 2026-11-26 | 채민 | `PATCH /scans`: `dose_per_time`·`dosage`에 `null`이 오면 422, 용량을 비우면 `{"text": ""}`로 보냄(읽을 수 없는 용량과 같게), 안 바꾼 칸은 빼고 보냄(설아님과 정함) |
| 2026-11-26 | 민정 | 1-1 `VALIDATION_ERROR` 응답 예시·필드 경로(대괄호)·대표 문구 추가, 4-1 `/auth/refresh` 비고에 재발급 때 만료일 14일 갱신 추가(#46 리뷰, #50) |
| 2026-11-27 | 민정 | 1-1 `METHOD_NOT_ALLOWED`(405) 추가, 없는 주소 404·서버 오류 500도 1-1 형식으로 내려준다는 내용과 깨진 JSON의 칸 이름 `body`, 깨진 업로드 본문 400도 같은 모양 추가(#52 리뷰) |
| 2026-11-30 | 민정 | 1-1 `VALIDATION_ERROR`: `UserMessageError` 문구만 `fields`에 그대로 내보내는 규칙 추가, 4장 `POST /users/me/profile` 칸별 사유·409 문구 추가(#109 리뷰) |
| 2026-11-30 | 채민 | 6장 `GET /drugs`(#80 리뷰): 설명을 상품명 검색으로 고침(성분명 검색은 2차), 비고에 먹는 약 거르기(직접 입력은 `is_oral = false`만 빼고 `null`은 남김, OCR 매칭은 거르지 않음) 추가, `q`·`limit` 에러가 함께 오는 것 명시 |
| 2026-11-30 | 설아 | 5장 `get_confirmed_prescription()` 구현에 맞춤(#74): Tortoise라 `db` 인자 제거, 반환 타입 `ConfirmedPrescription`(`app/dtos/prescription.py`), 에러 이름 `PrescriptionNotFoundError`, `load_prescription(prescription_id)`, `condition_summary` 추가 경우·시간표 없는 회차 처리 비고 |
| 2026-11-30 | 설아 | 5장 `get_confirmed_prescription()` 반환에 `drug_name_raw` 추가(채민님 리뷰: `verify_guide()` VERI-004 ⓑ 허용 이름) |
| 2026-11-30 | 설아 | 5-0 문구 규칙(민정님 리뷰): 식전·식후 0분은 분 빼기(`아침 식후`), 1·2회 묶을 때 끼니 붙이기(`1일 2회 아침·저녁 식후 30분`). 4장 `GET /intakes` 예시·비고와 5장 홈 예시의 문구도 함수 결과에 맞춤(민정님 섹션은 확인 요청) |
| 2026-11-30 | 채민 | 6-2 빠진 약 알림 확정(#45): `ocr_done` 응답에 `possibly_missing[]`(`page_no`, `raw_text`, `drug_name`, `drug_id`, `item_name`) 추가, 이미 목록에 있는 약은 알리지 않음, 같은 `drug_id`를 추가하면 알림 삭제, 검사 실패 시 빈 배열 |
| 2026-11-30 | 민정 | 4장 `create_prescription()` 구현에 맞춤(#61): Tortoise라 `conn` 인자, 입력은 `PrescriptionIn` 또는 dict·`timing` 등은 글자로 받아 `validate_drug_input()`이 검사, 반환 `CreatedItem` 칸, `DRUG_NOT_FOUND`·`is_oral` NULL 허용·OCR 종료 처방 저장, 등록 시각과 같은 회차 포함, 확정 때 `masked_lines`·`step`도 NULL, 분 없는 식전·식후는 끼니 시각, `start_guide_generation()` 반환을 `guide_ids`로 |
| 2026-12-01 | 민정 | 4장 `create_prescription()`: `background_tasks`를 필수로(기본값 `None` 삭제). `start_guide_generation()`(7-7)이 꼭 받아야 하고, 6장 확정 API도 이미 넘김(#61) |
| 2026-12-01 | 민정 | 4장 `POST /prescriptions` Request Body: 직접 입력에 없는 칸에 `raw_text` 추가(11/22 6장에 생긴 OCR 원문 칸), 보내도 무시한다고 명시(#61) |
| 2026-12-01 | 유정 | 7-1·7-7 생활습관 가이드를 11/27 회의 결정(약 주의사항에서 건강 프로필에 맞는 줄 고르기)으로 수정: 카드 모양(`items[]`: `text`·`my_situation`은 LLM·검사, `source_text`는 원문·검사 안 함, `is_contraindication`), 금기 카드는 빼지 않고 고정 문장, 생활습관 프롬프트 규칙(채민님 #113리뷰 1·2·3). 7-6 SSE 비고를 nginx 기준으로 수정 |
| 2026-12-01 | 유정 | 채민님 #127리뷰 반영: 7-1 `공통` 금기 카드 고정 문장, 검사로 카드가 모두 빠졌을 때 문구, 7-7 생활습관 프롬프트 숫자 단위 |
| 2026-12-01 | 유정 | 설아님 #127리뷰 반영: 7-6 `sources` 근거 설명을 약 근거(`drug_id`)와 질환 자료 근거(2차, `rag_document_id`)로 정리, 가짜 응답 API의 생활습관 예시를 7-1 카드 모양으로 |
| 2026-12-01 | 채민 | 6장 OCR 줄에 없는 약 빼기(#102, 설아님 리뷰): `POST /scans` 비고에 빼는 조건·LLM 단계 남은 시간 제한 추가, `no_drug_found` 설명에 모두 빠진 경우 포함, 6-2 빠진 약에 뺀 줄이 알림 후보로 남음을 추가 |
| 2026-12-01 | 설아 | 배포를 Nginx 기준으로(ARCHITECTURE D2, 11/27 회의 안건 1): 3-1 배포 두 행, 4-1 쿠키·배포 구조·Plan B 행, 열린 질문 2번. 생활습관 카드(#127)에 맞춰 1-3 `sources` 행, 5장 `verify_guide()` 출력 표 문구 수정(민정님·채민님 구역은 PR 리뷰로 확인) |
| 2026-12-01 | 유정 | 설아님 #144리뷰 반영: 7-1 비고에 공용 함수 이름 추가(30초 판단 `is_guide_timed_out()`, 먹는 법 문장 `build_easy_text()`) |
| 2026-12-01 | 민정 | 4장 `create_prescription()` 7단계 문서 확정을 조건부 UPDATE로(`user_id` 같고 `ocr_done`일 때만, 아니면 `DOCUMENT_NOT_READY` 409로 전체 취소. 설아님 #131 리뷰) |
| 2026-12-01 | 유정 | 설아님 #144리뷰 반영: 5장 `get_confirmed_prescription()` 반환에 `is_oral` 추가(5-0 표·반환 예시), 가이드 먹는 법 문장은 먹는 약만 "드세요", 그 밖에는 "사용하세요" |
| 2026-12-01 | 채민 | 6-1에 `step`·`masked_lines` 저장 칸(`medical_documents`, 마이그레이션 2) 설명 추가, 확정 처리 순서 2(4장 `create_prescription()` 7단계와 맞춤)와 `DELETE /scans` 비고에 `step`·`masked_lines` 비우기 반영(REQ-NFR-004, #63) |
| 2026-12-02 | 채민 | 6장 `PATCH /scans/{scan_id}` 빈 본문 `{}`·모르는 칸만 보낸 본문 422(`fields.body`) 추가, `"drugs": null` 422(`fields.drugs`, 설아님 리뷰), `POST /scans/{scan_id}/confirm` 에러에 `DRUG_NOT_FOUND`(422) 추가 (#103) |
| 2026-12-02 | 민정 | 4장 `GET /intakes` 비고: `get_daily_intakes()` 인자를 `conn`(Tortoise)으로, 반환 `DailyIntakes`·응답 모양 위치(`app/dtos/intake.py`) |
| 2026-12-02 | 민정 | 설아님 #147 리뷰 반영: 4장 `GET /intakes` 비고에 필요시 약은 복용 기간(시작일 ~ 종료일) 안인 날만 `as_needed_items`에 보여준다는 기준 추가 |
| 2026-12-02 | 민정 | 4장 `recalculate_schedule()`: 인자를 `conn`(Tortoise)으로, 약 행 잠금 추가, 경계를 `≥ now`로(`create_prescription()`과 같게), 같은 회차·같은 날 기록이 상태와 상관없이 있으면 다시 만들지 않음, 꽃 재판정은 `judge_flower()` 나온 뒤, 조건 저장은 부른 API가 한다는 비고 |
| 2026-12-02 | 설아 | 1-1 `DRUG_NOT_FOUND` 설명에 OCR 확정(6장)도 추가하고, 코드 문구를 명세("약을 다시 검색해서 골라 주세요")에 맞춤(#149 리뷰) |
| 2026-12-02 | 설아 | 5-0 `reason`: 조건은 다 아는데 시간표가 `needs_check`이거나 시간표 행이 없는 회차는 `timing_unknown`(#147 리뷰, 민정님 동의). 4장 `GET /intakes`와 5장 조회가 같은 `dose_reason()`·`dose_schedule_status()`를 씀 |
| 2026-12-02 | 채민 | 6장 `POST /scans` 비고에 처리 순서·파일 저장 위치 추가, 원본 이미지 API `Content-Type`을 jpeg·png로(PDF 페이지는 png), 3시간 지난 뒤 410 비고 추가 (#65) |
| 2026-12-02 | 채민 | 설아님 #153 리뷰 반영: 6장 원본 이미지 API 에러에서 `DOCUMENT_NOT_READY`(409) 빼기(업로드 때 이미지를 만들어 둠), `POST /scans` 비고에 하루 20회 동시 요청 한계(1차 허용) 추가 |
| 2026-12-02 | 설아 | 백엔드 배포를 민정님에서 재경님으로 변경 (11/27 회의록 안건 1 반영) |
| 2026-12-03 | 채민 | 6-2 확인 표시 규칙: 정·캡슐·포 1회 용량이 4 초과(예: `10정`)여도 `needs_check: true`(OCR·고친 용량, #159 리뷰 결정, #163) |
| 2026-12-03 | 유정 | 7-1 복약 `fallback` 표 원문을 `build_drug_sources()` 결과로 변경, `symptom` 묶음 규칙 추가, 7-7 처리 순서 3에 복약 원문 고르기 규칙(`see_doctor_source`·3,000자·칸별 3·3·2개) 반영(설아님 #171리뷰) |
| 2026-12-03 | 설아 | 5장 `GET /home` 칸 묶기: 같은 끼니 + 식전/식후, 30분 이내 회차를 한 칸으로, `slot_label`을 `아침 식후`처럼(REQ-MED-009 묶음 규칙을 홈 표시에 먼저 적용, 12/3 회의 결정 대기). 4장 `GET /intakes`는 그대로 |
| 2026-12-03 | 민정 | 4장 `recalculate_schedule()`: 계산된 시각이 같은 회차가 둘이면 아무것도 바꾸기 전에 `timing` 422, 다른 회차가 같은 날·같은 시각 기록을 이미 가졌으면 만들지 않음. 오늘 안 먹은 칸을 이미 지난 시각으로 옮기면 오늘 칸을 새 시각으로 만듦(#151 채민님 질문). 6장 `PATCH /dose-conditions` 비고·4-9의 인자 이름을 `conn`으로 (#151 설아님 리뷰) |
| 2026-12-03 | 채민 | 6장 `PATCH /dose-conditions/{condition_id}` 구현에 맞춰 에러 추가: `timing: null`, 취침 전 + `meal`·`offset_min`, '필요시' 조건, 모르는 칸만 보낸 본문(422). 취침 전으로 바꾸면 저장된 끼니·분을 지운다는 비고. 확인 완료 기준을 4장 시간표 규칙에 맞춤(식전·식후는 `offset_min`이 비어도 `meal`만 있으면 완료). 같은 약에서 계산된 시각이 같은 회차 422(#166 리뷰) |
| 2026-12-03 | 채민 | 6장 `GET /drugs` 비고: 약 검색 유사도 기준을 0.3 → 0.35로 확정하고 매칭률 측정 근거 추가(12/1 회의 안건 6, #143, #124) |
| 2026-12-03 | 설아 | 5장 `GET /home` 칸 묶기 확정: 12/3 회의에서 REQ-MED-009 중 '같은 끼니·식전/식후 30분 이내 묶음'만 1차로 당기기로 결정(안건 3, #169). '회의 결정 대기' 표시 지움, 병용 주의 확인 뒤 묶기는 2차 |
| 2026-12-03 | 설아 | 4장 `GET /intakes` 비고·시간표 계산 2차 목록: 30분 묶음은 홈 표시에서만 1차(5장 `GET /home`)이고 이 API는 같은 시각끼리 묶는다고 고침, 시간표 계산 2차 목록에서 30분 묶음 뺌 (12/3 회의 안건 3, #169) |
| 2026-12-03 | 민정 | 4장 `PATCH /intakes` 구현에 맞춰 비고 추가(회원 행 잠금, 같은 상태면 처음 체크 시각 유지, 1차는 필요시 체크 기록 없음, 구현 위치). `[내부] judge_flower()` 항목 추가(담당: 재경, #172), `recalculate_schedule()` 5단계 연결 담당을 재경으로 표기(12/3 회의 안건 4) |
| 2026-12-04 | 유정 | 7-7 처리 순서 3 `see_doctor_source`: `의사와 상의`·`의사 또는 약사와 상의` 줄은 같은 줄에 `나타나`·`생기`·`증상`이 있을 때만 포함(임부·수유부 상의 줄 제외, 설아님 #171재리뷰) |
| 2026-12-04 | 유정 | 7-7 처리 순서 3 `see_doctor_source`: `의사와 상의`·`의사 또는 약사와 상의` 줄은 같은 줄에 `나타나`·`생기`·`증상`이 있을 때만 포함(임부·수유부 상의 줄 제외, 설아님 #171재리뷰) |
| 2026-12-04 | 채민 | 6장 `verify_guide()` VERI-001: 가이드에 `how_to_take`가 없으면 건너뜀(7-1 조회 때 채움, #171 리뷰·12/3 회의 안건 5, #123) |
| 2026-12-04 | 재경 | 4장 `create_prescription()` 6단계·`recalculate_schedule()` 5단계에 `[내부] judge_flower()` 연결 반영 및 회원 행 선잠금 규칙 명시 |
| 2026-12-04 | 유정 | 7-7 비고에 1차 연결 순서 추가: 복약 가이드 우선 연결(생활습관 가이드 연결까지 `failed` 처리), `verify_guide()` 전에는 검증 생략 후 `completed` 처리(12/03 회의 안건 5) |
| 2026-12-07 | 설아 | 4장 `GET /intakes` 비고: 홈 끼니 고르기는 `meal`만 보낸다고 고침(부분 수정으로 바뀐 6장 `PATCH /dose-conditions`와 맞춤, 채민님 #186 리뷰) |
| 2026-12-07 | 유정 | 7-7 처리 순서 6에 약 단위 실패·검증 함수 오류 시 `failed` 처리 추가, 비고의 검증 생략 문장을 복약 가이드 `verify_guide()` 연결로 변경(#183리뷰) |
| 2026-12-07 | 민정 | 4장 `POST /prescriptions`·`create_prescription()` 처리 순서 1: 이름에 먹는 약이 아닌 게 확실한 말(점안·주사·연고 등 10개)이 있으면 `drug_id`가 없어도 422 `drugs[i].drug_name`(12/2 회의 안건 5) |
| 2026-12-07 | 채민 | 6-2 `offset_min`·4장 `calculate_schedule()` 비고·6장 `PATCH /dose-conditions` 완료 기준: 원문에 분 없는 식전·식후는 인식 단계(표현 사전 `_offset()`)가 30분으로 채움(`식후 2시간`처럼 분 아닌 단위는 `null`, 설아님 리뷰). 시간표 계산에서 더하면 문구(`아침 식후`)와 시각(08:30)이 어긋나서 |
| 2026-12-07 | 설아 | 7-3 비고: 가이드 목록 빈 상태 문구를 와이어프레임 D-1과 같은 "처방을 등록하면 가이드가 만들어져요"로 맞춤 |
| 2026-12-07 | 유정 | 7-1 비고 `fallback` 표 아래에 같은 칸에서 여러 항목이 걸리면 처음 항목만 바꾸고 나머지는 빼는 규칙 추가, 7-7 처리 순서 6의 `failed` 경우에 문장 대체 중 오류 추가(#189리뷰 반영) |
| 2026-12-07 | 설아 | 6장 `verify_guide()` 생활습관 출력 예시를 실제 결과 모양에 맞춤: `drug_name`·`prescription_item_id`를 카드 값으로 채우고 `item_id`는 7-1 카드 번호(`l1`), `detail`은 코드 문구("복용 중단 권유 표현")로, 예시 위에 `l1`이 어떤 문장으로 걸렸는지 한 줄 덧붙임(#123 정리 7번, #180, 채민님 #193 리뷰) |
| 2026-12-08 | 설아 | 1-3·7-6 SSE 표 `error`: `error` 뒤에는 `done`을 보내지 않고 스트림을 닫는다고 적음(가짜 응답·실제 연결 같은 순서, #202 유정님 리뷰). 7-6에는 화면이 `done`·`error` 없이 끊긴 경우도 실패로 표시한다고 함께 적음 |
| 2026-12-09 | 채민 | 6-2 `is_oral`: 약 이름에 먹는 약이 아닌 게 확실한 말이 있으면 매칭과 상관없이 `false`(B-2 회색), `PATCH`로 이름을 고치면 다시 판단. 6-4에 `has_sure_non_oral_word()` 추가, 단어 목록과 함께 `text_rules.py`로 옮김(12/7 회의 안건 4, #188·#195 민정님 리뷰) |
| 2026-12-09 | 채민 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v2`로 올리고 비고에 v2 규칙 변경(ⓐ 놓침·끊은 뒤 설명·술 오탐, ⓑ 병 이름 속 약 이름)을 적음(#208, PR #204 리뷰 후속) |
| 2026-12-09 | 채민 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v3`로 올리고 비고에 v3 규칙 변경(ⓐ 끊은 뒤 설명 예외라도 같은 문장에 "괜찮아요·상관없어요·~도 돼요" 같은 허락 말이 오면 걸림)을 적음(#213, #211 리뷰 후속) |
| 2026-12-10 | 채민 | 6장 `verify_guide()`에 `drug_names` 입력(drugs 제품명 사전, VERI-004 ⓑ 상표명)과 ⓓ 한글 숫자 용량 규칙을 추가하고 `rules_version`을 `verify_rules_v4`로 올림(#213의 v3 다음). 6-4에 `load_drug_names()` 추가, 7-7 호출에서 넘겨 달라고 적음(NFR-014 검증 성능) |
| 2026-12-10 | 채민 | 6장 `GET /drugs`: 성분명 검색 추가(2차, #112). `matched_by`에 `ingredient` 추가, 성분 하나가 검색어로 시작하면 걸리고 상품명 결과 뒤에 붙임(단일 성분 → `word_similarity` → 짧은 이름 순). OCR 매칭(`match`)은 계속 상품명만 찾음. 근거로 성분명 데이터 확인 결과 추가. 괄호로 시작하는 성분도 찾고 쉼표가 든 검색어는 성분명으로 찾지 않음(PR #220 리뷰) |
| 2026-12-10 | 설아 | 4장 파트너 간단 가입·포인트 미지급 규칙을 3차 → 2차, 6장 근거 출처 대조(VERI-003)를 2차 → 3차로 표시 수정(12/9 회의 안건 3, 담당 섹션 밖이라 민정님·채민님께 공유) |
| 2026-12-10 | 설아 | 5장 약 상세 `drug_info`: 허가정보 약은 `precautions`의 '이상반응·부작용' 문단을 `side_effects`로 옮기고 `precautions`에서 뺌(복약 가이드와 같은 문단 규칙, 3,000자 제한 없음, 12/3 회의 안건 6, #171 후속) |
| 2026-12-10 | 유정 | 7-1 `how_to_take`에 `as_needed` 추가: 필요시 약 여부, 조회 때 확정 처방의 `is_as_needed` 그대로 사용(12/09 회의 안건 5) |
| 2026-12-10 | 설아 | 6-4에 `has_non_oral_hint_word()` 추가. 가이드 `NOT_ORAL_IN_NAME`과 drugs 만들기의 확실한 말 정규식을 `text_rules.py`의 `NOT_ORAL_NAME_SURE`·`NOT_ORAL_NAME_HINT`로 모음(12/3 회의 안건 7, 유정·채민 리뷰) |
| 2026-12-10 | 설아 | 5장 `GET /prescriptions?tab=` 약 카드에 `start_date` 추가. 시작 전인 약은 `remaining_days`가 총 일수라 화면이 "○월 ○일부터"로 보여 줌(#157 민정 리뷰) |
| 2026-12-10 | 유정 | 7-7 검증 호출: 복약 가이드에 `load_drug_names()` 결과를 `drug_names`로 넘김(30초 제한 안에서 조회, DB 오류 시 `failed`, #224 리뷰) |
| 2026-12-11 | 채민 | 7-A `GET /gardens/me` 추가(REQ-MED-006): 이번 달 날짜 칸(`flower`·`soil`·`empty`)과 어제까지 7일·30일 순응도. 복약 통계(MED-021) 3차로 순응도를 화단 위쪽에 표시(채민 제안, 재경 확인 대기) |
| 2026-12-14 | 채민 | 7-A `GET /gardens/me`에 `month`(가입한 달 ~ 이번 달)·`prev_month`·`next_month` 추가, 범위 밖·형식 오류 `VALIDATION_ERROR`(REQ-MED-020 화단 앨범, 3차. 재경과 담당 합의) |
| 2026-12-11 | 채민 | 7-A 순응도: 놓친 회차가 있으면 최대 99, 응답 예시 숫자를 7일·30일이 서로 맞게 고침(#249 리뷰) |
| 2026-12-11 | 채민 | 7-A 인용문을 재경 동의로 정리, REQ-MED-006 본문 반영(재경 동의, #249 리뷰). 응답 예시 빈 흙 날짜를 목 데이터와 맞춤 |
| 2026-12-11 | 설아 | 5장 졸음·어지러움 주의 배지(이슈 #77, 11/27 회의 안건 7 Backlog): 약 한 줄에 `drowsiness_label`(5-0, 목록·처방 상세·약 상세), 약 상세에 근거 줄 `drowsiness_lines` 추가 |
| 2026-12-11 | 채민 | 7-B 만족도 평가 추가(REQ-GUIDE-008): 가이드·챗봇 답변 `GET`·`PUT .../feedback`, 1회 + 덮어쓰기, '기타' 100자 글(`mask_text()`), `FEEDBACK_NOT_ALLOWED`(409). 다시 만들기 뒤에도 평가 유지(#260 리뷰, 팀장 확인) |
| 2026-12-11 | 채민 | 4장 시간표 계산: 자정을 넘는 식전·식후는 24시간 안으로 돌린 시각을 쓰고, 날짜 처리는 2차 회원 일과(REQ-MED-011)에서 정함(#250 리뷰, 담당 섹션 밖이라 민정에게 공유) |
| 2026-12-12 | 유정 | 7-1 만드는 중·실패 응답 예시에 `is_outdated`·`used_default_profile`·`disclaimer` 키 추가, 비고에 각 키가 어느 가이드 행 값인지와 행이 없을 때만 `null`이라고 명시(실제 응답과 맞춤) |
| 2026-12-12 | 유정 | 7-7 생활습관 가이드 생성 연결: `failed` 처리 문구 삭제, `guide_lifestyle_v2`(다른 약 이름 쓰지 않기, "~을 피하는 게 좋아요"), 검증에 `drug_names` 전달, `prompt_version_id` 저장. 7-1 `used_default_profile`을 생활습관 가이드 행 기준으로 변경 |
| 2026-12-14 | 채민 | 6장 `POST /scans` 비고: 전자 PDF 바로 읽기(REQ-OCR-002 2차). 글자 있는 PDF 페이지는 OCR 없이 읽고, 기준을 못 넘는 페이지만 OCR. 응답 모양은 그대로 |
| 2026-12-14 | 민정 | 6장 `POST /scans` 비고: PDF 그리기·읽기를 워커로 옮긴 처리 순서(큐, 90초는 업로드 시각부터, Redis 장애 시 202 뒤 `timeout`), 실패 사유 `ocr_error`에 "PDF 페이지를 그리지 못함". 원본 이미지 API: 읽는 중(`uploaded`) `DOCUMENT_NOT_READY`(409) 다시 넣음(12/2 #153에서 뺀 것, 업로드 때 이미지를 만들지 않게 돼서), 그림이 없는 PDF 페이지(그리다 실패했거나 그리기 전에 시간 초과)는 404 (NFR-002, 채민·설아 확인) |
| 2026-12-14 | 채민 | 7-C 알약 확인 추가(REQ-EXT-001, 3차, 설계까지만 하고 구현하지 않음 — #269 팀장 결정): `POST /pill-checks` 사진 1장 → 지금 먹는 처방 약 중 후보 최대 3개와 일치 점수(각인 50·모양 25·색 25). 각인 비교 표(사진에만 각인 있으면 뺌, 한 글자 차이는 3자 이상만), 각인 0점이면 `is_confident: false`, `reason`에 `no_match`와 화면 문구, 구현할 때 지킬 점 추가(#269 리뷰). 하루 20회, 사진 저장 안 함 |
| 2026-12-14 | 채민 | 7-D `GET /stats/me?period=` 추가(`week`·`month`·`year`)(REQ-MED-021 복약 통계, 3차. 12/14 재경에게서 넘겨받음): 일주일(어제까지 7일, 요일·시간대 4개·놓치기 쉬운 시간대), 한 달(순응도·꽃 수·그달 안 최장 연속, 재경 동의), 1년(잔디·월별 순응도). 계산은 7-A와 같음 |
| 2026-12-14 | 재경 | 7-E `GET·POST·PATCH·DELETE /visit-questions` 추가(REQ-MED-015 진료 준비 질문 목록, 2차): 직접 작성·버튼 추가·병원/약국 이동·물어봤어요·답변 메모(최대 500자)·자동 질문 고정 문구·원인 해소 시 `resolved_at`·처방 삭제 시 미확인 자동 질문 삭제 |
| 2026-12-14 | 설아 | 5장 `GET /home` `week`: 오늘−6일 ~ 오늘 → 이번 주 일요일 ~ 토요일, 오늘 이후 칸은 done 0·bloomed false(응답 예시도 11/15~11/21로). 4장 `GET /intakes` 조회 범위 설명 문구만 맞춤. 조회(오늘−6일)·체크(오늘−3일) 범위는 그대로 (12/14 디스코드) |
| 2026-12-14 | 채민 | 7-2-1 가이드 다시 만들기 추가(REQ-GUIDE-005 2차, 유정에게서 넘겨받음): `POST .../guides/regenerate`, 처방 하나에 하루 3회(복약 행 `regen_count`, KST), 초과 `RATE_LIMITED`(429), 다 만들기 전 `GUIDE_NOT_COMPLETED`(409), 캐시 없이 새로 만듦. 7-1 `medication.regen_left`, 프로필 배너 비고의 "1차는 다시 만들기가 없어서" 문장 고침 |
| 2026-12-14 | 채민 | 6장 6-5 `record_guide_attempt()` 추가(REQ-VERI-006 2차): 가이드 시도마다 `guide_attempts`에 통과 여부·실패 사유(종류·`item_id`만, 문장·약 이름 없음)·시도 종류·프롬프트 버전·검증 시간 저장, 경로별로 남는 줄 표. `verify_guide()` 관련 테이블 줄과 비고(`item_checks`는 계속 fallback만, '출처 확인됨'은 7-7 `mark_verified()`), 0장 내부 함수 표에 한 줄 |
| 2026-12-14 | 채민 | 7-1 `check`에 2차 `verified`('출처 확인됨') 기준과 예시, 7-2 [다시 시도]가 `attempt_type="user_retry"`를 넘김, 7-7 관련 테이블에 `guide_attempts`와 처리 순서 6에 `mark_verified()`·`record_guide_attempt()`·`guides.prompt_version_id` 채우기(REQ-VERI-006 2차. 유정 담당 구역이라 PR에서 확인 요청) |
| 2026-12-15 | 채민 | #264 머지에 맞춰 VERI-006 정리(#276 리뷰): 6-5 생활습관 시도도 `guide_attempts`에 남김("줄을 남기지 않는 경우"에서 뺌), 시도 기록의 프롬프트 버전은 가이드 종류별. 7-7 처리 순서 6에 `WrittenGuide.mark()`(복약만 `mark_verified()`), `guides.prompt_version_id`는 `_write_*`가 저장 |
| 2026-12-15 | 채민 | #275 리뷰 반영: 7-2-1 다시 만들 때 `used_default_profile`을 지금 건강 프로필 기준으로 다시 넣음, VERI-006(#276) 연결 비고. 4장 `PUT /users/me/health-profile`·7-1 배너 문구 "입력한 건강 프로필은 [가이드 다시 만들기]를 누르면 반영돼요"(팀장 결정), 7-B 비고 담당 채민 |
| 2026-12-15 | 채민 | 7-2-1 다시 만들기가 `attempt_type=manual_regenerate`로 큐에 넣음(#275·#276 연결, VERI-006) |
| 2026-12-15 | 채민 | 6장 `verify_guide()` 비고: 생활습관 프롬프트 버전을 `guide_lifestyle_v2`로 맞추고(7-7·#264와 같게, 유정 요청), 프롬프트 버전은 서버 로그가 아니라 `guides.prompt_version_id`에 저장한다고 바로잡음(#281 리뷰) |
| 2026-12-15 | 채민 | 6-6 `check_evidence()` 추가(REQ-VERI-003 3차, #283 리뷰로 `mark_verified()` 삭제): 임베딩 유사도 0.75 이상인 복약 문장에만 `verified`, 문장 제거·`needs_check` 없음(측정 `docs/verify_performance.md` 7장). 7-1 `check` 비고·7-7 처리 순서 6에 3차 줄, 6장 비고·6-5 `prompt_version_id` 비고 정리 |
| 2026-12-15 | 채민 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v5`로 올리고 비고에 v5 규칙(ⓐ 증상 조건 뒤 "멈추지 말고"처럼 원문 중지 지시를 뒤집은 문장, "드시기를 멈추고", 조건 "~ㄹ 경우·때", "임의로·마음대로" 예외)을 적음(#263·#287 리뷰) |
| 2026-12-15 | 재경 | 7-F `[PATCH] /api/v1/users/me`(REQ-USER-009), `[DELETE] /api/v1/users/me`(REQ-USER-011) 명세 작성 |
| 2026-12-15 | 설아 | 5장 `GET /home`: '오늘'은 응답 `is_today`·`date`로만 정함(2차 일과 기준 하루, #294 채민 리뷰), date 생략 시 '오늘' 설명, 2차 `slots[].items[]`에 `schedule_id`·`is_adjusted`. `GET /prescriptions/{prescription_id}` `doses[]`에 같은 두 칸, 2차 `dose_time`은 오늘 일과 종류 행의 '쓰는 시각'(처방 상세·`get_confirmed_prescription()`, #296 채민 리뷰) (#294 4-10) |
| 2026-12-15 | 민정 | 4-10 2차 생활 일과·시간표 추가(REQ-USER-013·MED-011·MED-010): `GET·PUT /users/me/daily-routines`, `POST /users/me/daily-routines/preview`(변경 전후 팝업), `PATCH /dose-schedules/{schedule_id}`(직접 조정, 경고 `after_meal_moved_before`·`before_meal_moved_after`·`order_changed`), `[내부] routine_today()`. 공통 규칙: 요일별 일과는 12/18 뒤, 주말 → 평일 → 기본값(주말 일과 없으면 `weekend` 행 없음), 하루 = 기상 ~ 다음 기상 전(기본 일과도 00:00~07:00은 어제), 복용 기록 시각 = 조정 ?? 계산, '먹지 않음' 끼니는 `meal_skipped`. 4-9 25~33 (12/15 설아·재경 디코 답 반영) |
| 2026-12-15 | 민정 | 4-11 처방 수정·삭제 추가(REQ-MED-004): `PATCH /prescriptions/{prescription_id}`(처방 정보·1회 용량 문구·복용 일수만, 처방일을 고쳐도 `start_date` 그대로, 지금 이후 `pending`만 다시 만듦, 용량·일수가 바뀌면 가이드 `is_outdated`), `DELETE /prescriptions/{prescription_id}`(지우기 전 미확인 자동 질문 삭제, CASCADE로 기록·가이드 삭제, 오늘 꽃만 다시 판정, 데모 회원 403). 4-10 '먹지 않음' 회차만 기록에서 빼기, 4-9 32~35 (12/15 설아 디코 답). 4-9 27 경고 기준 확정(12/15 유정 동의) |
| 2026-12-15 | 유정 | 7-6 ④ 근거 검색: 약 정보는 `drugs`, 생활 지침은 `search_chunks()`로 질문과 가까운 `rag_chunks` 조각 5개(코사인 거리, `langchain-postgres` 대신 SQL 직접 조회, `source_type = guideline`, 질문은 `mask_text()` 후 임베딩, `llm_call_logs` `purpose = embed` 기록, #262 리뷰). `sources` 생활 지침 근거 `rag_document_id`를 1차로, 관련 테이블에 `rag_chunks` 추가. 7-7 1차 가이드는 근거 검색 미사용으로 수정 |
| 2026-12-15 | 민정 | #294 리뷰 반영: 4-10 하루 경계를 기상 → 취침과 다음 기상 사이 가운데(기본 03:00)로, 같은 약 회차 비교는 경계부터 잰 분, 사용량 상한은 KST 0시 그대로(`kst_day_start()`), `routine_today()` 설명. 미리 보기·`PUT` 3번 새 주말 행도 `use_calculated`로 고름, `PUT` 6번 새 조정 경고 질문 추가·약 단위 해결 조건. 4-11 `total_days`는 바뀔 때만 검사, 처방 수정은 `is_outdated`를 켜지 않음. 4-9 34·35 ✅ (설아·채민·재경 리뷰) |
| 2026-12-15 | 민정 | 1-3 SSE 표 `sources` 행을 7-6과 같게 맞춤: 생활 지침 근거는 `rag_document_id`(`name`은 `rag_documents.title`), 가이드 쪽 설명인 "(7-1 비고)"는 뺌 (#290 리뷰 "다음 PR" 3번) |
| 2026-12-15 | 채민 | 6-6 `check_evidence()`: 근거 대조 임베딩도 `llm_call_logs`에 `purpose = embed`로 남김(함수 모양에 `user_id`, 7-7이 그 가이드 회원을 넘김, #290 리뷰). 7-7 비고 한 줄(유정 허락) |
| 2026-12-15 | 유정 | 복약 가이드 프롬프트를 `guide_medication_v2`로 올림(6장 `verify_guide()` 비고·7-7 비고의 버전 이름): 원문의 중지·금지 지시를 반대로 쓰지 않기, "드시면 안 돼요"·"드시지 마세요" 쓰지 않기, 약 종류 이름도 쓰지 않기(#263 리뷰) |
| 2026-12-16 | 재경 | 7-A `GET /gardens/me`에 `streak`(2차)·`rest_tokens_left`·`rest` 상태(3차) 추가 및 `[POST] /api/v1/gardens/me/rest-day`(REQ-MED-024 쉼표, 일요일~토요일 주, 3차) 명세 작성, 4장 `judge_flower()` 쉼표 유지 규칙 반영(#291) |
| 2026-12-15 | 설아 | 데모 계정으로 둘러보기(REQ-USER-014 2차): 4장 `POST /auth/demo` 추가, 4-0에 `DEMO_NOT_ALLOWED`·`DEMO_CLOSED`·`DEMO_UNAVAILABLE`, `GET /users/me`에 `is_demo`, `POST /prescriptions`·`POST /scans`·7-2·7-2-1·7-6 에러에 데모 제한, 7-B 집계에서 데모 제외, 1-1 `RATE_LIMITED` 설명. 3장 목록에 `/auth/demo`와 빠져 있던 7-2-1 줄 추가 (민정·채민·유정 허락) |
| 2026-12-15 | 설아 | 7장 `llm_call_logs` 비고에 `is_demo`(2차, USER-014): 호출 시작 때 데모 회원 여부를 적고, 데모 전체 하루 AI 사용량 상한을 이 칸으로 셈 (유정 허락) |
| 2026-12-15 | 설아 | 4장 `POST /auth/demo` 데모 회원 기능 제한 표에 처방 삭제 막음(`DEMO_NOT_ALLOWED`)·처방 수정 허용 추가(12/15 디스코드 생활 일과 API 스레드). **민정 확인 필요**: MED-004 삭제 API(`DELETE /prescriptions/{prescription_id}`)를 4장에 넣을 때 에러에 `DEMO_NOT_ALLOWED`(403, 데모 회원)도 함께 적어 주세요 |
| 2026-12-16 | 유정 | 6-4 `mask_text()`에 `user_name` 추가, 7-6 ① 챗봇 질문 속 회원 이름(`User.name`)은 이름표가 없어도 `[이름]`으로 가림(2차, #101) |
| 2026-12-16 | 민정 | 4-10 구현하며 정한 것: 미리 보기에 주말 일과를 지울 때 없어질 `weekend` 행, `PUT` 같은 시각 422의 칸·사유, 남긴 조정값 경고 다시 판정(확인 필요 회차는 비움, '새로 생긴 경고' = 전에 없던 회차), `PATCH /dose-schedules` 경고 판정 세부(경계부터 잰 분, 끼니 경고 먼저) |
| 2026-12-17 | 민정 | 4장 `POST /prescriptions` 에러·4-10 '기존 API에 더하는 칸': `create_prescription()`이 회원 일과로 계산, `meal_skipped`는 `conditions_to_confirm`에서 뺌(설아 디코 답), 같은 시각 두 회차는 422, `uses_default_routine` 실제 값 |
| 2026-12-17 | 민정 | 6장 `PATCH /dose-conditions` 응답에 `reason` 추가, `meal_skipped` 회차는 `needs_confirm: false`·`remaining_to_confirm`에서 뺌(설아 요청, 채민 섹션). 4장 `recalculate_schedule()`의 `remaining_to_confirm`도 같이 |
| 2026-12-17 | 민정 | 4-10 '기존 API에 더하는 칸': 홈 `schedule_check_items`와 5장 처방 상세·약 상세·내 약 목록·`get_confirmed_prescription()`은 오늘 일과 기준으로 `meal_skipped`(가이드 시각도 주말엔 주말 시각, 12/16 회의) |
| 2026-12-17 | 유정 | 7-6 정정 안내(VERI-007, 2차): `correction` 이벤트 추가(1-3 표 포함), `verify_status`·`correction_note` 저장 규칙(E11에서 미룬 것), 6-4 `check_full()`에 `drug_names` 추가. 스트리밍 중 실시간 거르기와 용량 숫자 검사는 3차 |
| 2026-12-17 | 설아 | 4장 데모 전체 하루 AI 사용량 상한·7장 `llm_call_logs` 비고: 챗봇 답변 스트림과 임베딩 호출에도 `is_demo`를 적고, 상한에서는 임베딩(`purpose = embed`)을 뺌(USER-014, 유정 허락 범위) |
| 2026-12-17 | 설아 | 4장 `POST /auth/demo` 데모 회원 기능 제한 표·4-0 `DEMO_NOT_ALLOWED` 설명에 프로필 사진 올리기(7-F `PATCH /users/me`의 `profile_image`) 막음 추가(12/17 팀장 결정). **재경 확인 필요**: 7-F 에러에 `DEMO_NOT_ALLOWED`(403, 데모 회원이 `profile_image`를 보냄)를 함께 적어 주세요 |
| 2026-12-17 | 설아 | 7-6 ⑦ `sources` 약 근거를 질문·답변에 이름이 나온 복용 중인 약만으로 줄임(LLM 입력은 그대로, 데모 샘플에서 질문과 상관없이 약 7개가 모두 붙던 문제), 처리 순서 비고에 이름 찾는 규칙 추가, 1-3 SSE 표 `sources` 행도 같게 맞춤. 7-6은 유정님 구역이라 PR 리뷰로 확인(12/17 디스코드 유정·설아) |
| 2026-12-17 | 설아 | 7-6 ③ 범위 확인: 복용 중인 약을 괄호·용량을 뗀 제품명·염을 뗀 성분명으로 찾기, 건강 관련 낱말에 `마셔`·`마셨`·술 이름 추가(전체 이름만 비교해 복용 중인 약 질문이 범위 밖이 되던 문제). 유정님 구역이라 PR 리뷰로 확인 |
| 2026-12-17 | 유정 | 6-4 `check_full()`: 최근 대화의 회원 질문에 나온 약·질환 허용, 끊거나 바꾸지 말라는 안전 안내 ⓐ 제외(잊은 약 건너뛰기는 검사), #303 리뷰 |
| 2026-12-17 | 설아 | 7-7 비고의 'Temperature 0.1~0.2 고정'을 'Temperature는 보내지 않고 구조화 출력으로 형식 고정'으로 고침(NFR-017 문구 정리, 코드는 그대로) |
| 2026-12-17 | 민정 | #304 설아 리뷰 반영: 4장 `recalculate_schedule()`에 `changed`(바꾸기 전 조건)를 받아 새로 `meal_skipped`가 된 회차만 `routine_conflict` 질문, 같은 시각 422 문장을 조건이 같을 때와 일과 때문일 때로 나눔(6장 `PATCH /dose-conditions` 에러도, 채민 섹션), `PUT /daily-routines`는 지울 기록을 바꾸기 전 일과의 복용 일시로 고름, 처방 등록·재계산·일과 저장의 '오늘'은 회원 일과 기준. '기존 API에 더하는 칸': 회차 `reason`은 저장된 시간표 행 기준, 홈 칸 순서·`slot_status`·`next_dose`는 복용 일시 기준 |
| 2026-12-17 | 민정 | 4-10 `PATCH /dose-schedules` 구현하며 정한 것: 422 칸·사유(확인 필요 회차, 복용이 끝난 약, `adjusted_time` 칸 없음), `applies_from`의 '안 지남' 기준(오늘·지금 이후는 회원 일과의 날짜 경계·복용 일시)과 그 행이 안 쓰이는 날 건너뛰기, `visit_question_added` 뜻, `recalculate_schedule()`은 부르지 않음 |
| 2026-12-17 | 설아 | 5장 `GET /home` 비고: 빈 상태는 오늘을 볼 때만, 지난 날짜는 처방이 끝났어도 그날 약통을 보여 줌. 빈 상태에서도 이번 주 기록이 있으면 요일 줄을 보여 줌(처방이 끝난 뒤 지난 기록을 고치는 길, 응답 모양은 그대로, #309 리뷰) |
| 2026-12-17 | 유정 | 7-5-1~7-5-3 이전 대화 목록·내용·지우기 추가(2차, CHAT-003), 7-5 비고에 대화방 제목 규칙, 3번 API 목록에 3줄 추가 |
| 2026-12-18 | 설아 | 4장 `POST /auth/demo` 비고: 원본 회원을 직접 입력 한도·데모 AI 상한에서 빼고, `--reset`은 실패하면 기존 원본 회원을 남김. IP 한도는 원본 준비 확인 뒤에 셈(USER-014, #289 재경 리뷰) |
| 2026-12-18 | 민정 | #310 설아 리뷰 반영: 4장 `recalculate_schedule()` 처리 순서 4와 4-10 `PATCH /dose-schedules`에 '새 시각이 오늘 남은 칸과 같으면 그 회차 오늘 칸은 옛 시각 그대로, 내일부터' 추가, `applies_from`은 다시 만든 기록에서 읽고 남은 기록이 없으면 `null`(시작 전 처방은 첫 기록 날짜) |
| 2026-12-18 | 민정 | #310 재경 리뷰 반영: 4-10 `PATCH /dose-schedules` 422 시각 형식을 생활 일과와 같은 `"HH:MM"`로 맞춤(초·시간대·한 자리 시도 422) |
| 2026-12-18 | 민정 | #304 재경 리뷰 반영: 4장 `recalculate_schedule()` 처리 순서 2에 직접 바꾼 시각이 낀 '쓰는 시각' 겹침 422("직접 바꾼 복용 시각이 다른 회차와 겹쳐요", 새 weekend 행이 이어받을 평일 조정 시각 포함). 4-10 '하루'의 복용 일시(그날 경계 기준)는 문장 그대로이고, 평일↔주말이 바뀌는 날 전날 경계를 쓰던 코드를 문서에 맞춤 |
| 2026-12-18 | 민정 | #304 설아 리뷰 반영: 4-10 '하루' 경계를 `D` 일과의 취침과 `D+1` 일과의 기상 사이 가운데로(취침이 다음 기상보다 늦으면 다음 기상), 실제 복용 일시는 `log_date` 일과만으로 구한 경계 기준, `routine_today()` 설명 |
| 2026-12-18 | 유정 | 7-7 `guide_attempts.prompt_version_id`: 복약 가이드 v2 모델을 Sonnet으로 바꾸며 등록 스크립트가 `prompt_versions.model`만 고치므로, #313 재배포 전 v2 시도는 Haiku 호출이고 호출별 모델은 `llm_call_logs.model`로 확인 |
| 2026-12-18 | 설아 | 4장 `POST /auth/demo` 비고: 처방 삭제를 막는 이유에서 '삭제 API 경로는 아직 이 문서에 없어 MED-004 명세가 들어올 때 맞춥니다' 문장 삭제(4장 `DELETE /prescriptions/{prescription_id}`가 들어와 낡은 문장, 문서만) |
| 2026-12-18 | 유정 | 7-6 `content` 앞뒤 공백 제외 1~500자, 공백만 보낸 질문 422 (CHAT-003 대화방 제목 빈 글자 방지) |
| 2026-12-18 | 유정 | 7-5-2 `status`: 60초가 지난 `streaming`은 `failed`로 표시, 응급 질문은 `failed`여도 `notice` 유지. 7-6 응급 종류를 답변 행 생성 시 저장(#312 리뷰) |
| 2026-12-18 | 민정 | 4-11 처방 수정·삭제 구현 세부: PATCH 병원명·메모 앞뒤 공백·빈 글자는 `null`, 같은 약 두 번 422, `items: []`만 보내면 `fields.body`, 끝난 약을 늘리면 지금 일과로 시간표 다시 계산(겹치면 `items[i].total_days` 422)·지난 날은 안 채움, 확인 필요 약은 늘려도 기록 없음, 복용 일수가 바뀌면 오늘 꽃 다시 판정. DELETE 데모 403을 먼저 봄, 가이드 생성 중 삭제 비고 |
| 2026-12-18 | 설아 | 7-7 처리 순서 3: 복약 가이드는 LLM에 보낼 약이 6개 이상이면 최대 5개씩 나눠 동시에 호출(약 8개 한 번 호출이 최대 23.9초로 제한 25초에 거의 닿음) |
| 2026-12-18 | 유정 | 6장 `verify_guide()` VERI-004 ⓑ: 생활습관 카드는 그 카드 `source_text`에 있는 약 이름 허용(#314 리뷰) |
| 2026-12-18 | 유정 | 7-1 검증에 걸린 문장 표시를 원문 대체 '원문 그대로'와 고정 문구 대체 '확인이 필요해요'로 나눔: 관련 화면, 1차 실패 처리, `status` 표, `check` 비고(#319 리뷰, 와이어프레임 D-2와 같음) |
| 2026-12-18 | 재경 | 7-F `PATCH /users/me` 에러에 `DEMO_NOT_ALLOWED`(403, 데모 회원이 `profile_image`를 보냄) 반영 (#317 리뷰) |
| 2026-12-19 | 설아 | 7-7 처리 순서 3: 복약 가이드를 한 번에 부르는 약 수를 최대 5개 → 2개로(LLM에 보낼 약이 3개 이상이면 나눔). Haiku high가 약 4개를 한 번에 부르면 최대 66.6초이고 답이 잘림(12/19 측정, 5주차 멘토링 안건 1) |
| 2026-12-19 | 설아 | 7-1·7-2·7-7 가이드 시간 제한 30초 → 5분, 7-7 복약 가이드 호출을 Haiku effort high·`max_tokens` 16,000·호출 제한 60초로(12/19 팀장 결정, 5주차 멘토링 안건 1, `docs/guide_model_comparison.md` 4-4) |
| 2026-12-19 | 설아 | 6장 `POST /scans` 비고에 CLOVA 대기 규칙(동시 5건, 기다린 시간은 90초에 포함) 추가, 7-C 동시 호출 제한 4개 → 10개(#288 리뷰, 12/15 회의록. 코드는 이미 반영돼 있어 문서만) |
| 2026-12-19 | 설아 | 채민 부트캠프 수료로 채민 담당을 설아로 넘김(12/19 팀장 결정): 맨 위 담당 표, 2장 API 목록 담당 칸, 3-1 개인정보 가리기 함수, 6장·7-A·7-B·7-C·7-D 담당 줄과 `START~END` 표시. 지난 결정·변경 이력의 이름은 그대로 둠 |
| 2026-12-19 | 유정 | 7-6 ③ 범위 확인: 질문도 NFKC·소문자로 맞춰 약 이름과 비교(영문 대문자 약 이름 질문이 범위 밖이 되던 문제, #305 리뷰) |
| 2026-12-19 | 유정 | 7-6 약 이름 찾기: 성분명 염 목록 보완(캄실산염·옥살산염·황산수소염·프로판디올·메독소밀·실렉세틸), 무기염은 염을 떼지 않음. ③ 건강 관련 낱말에 자몽·커피·우유 추가(#305 리뷰) |
| 2026-12-19 | 설아 | 7-G 알림(2차) 새로 씀: 웹 푸시 구독 `POST·DELETE /push-subscriptions`, 발송 작업 `send_dose_pushes()`. 본인 복약 알림은 웹 푸시, 카카오톡 '나에게 보내기'는 기록용(12/19 직접 시험·팀장 결정). 3장 목록에 두 줄 추가 |
| 2026-12-19 | 설아 | 7-G `POST /push-subscriptions` 422: 응답은 공통 형식(1-1), '알림을 켜지 못했어요' 문구는 화면이 고정 문구로 보여 줌 (구현 중 공통 처리기와 맞춤) |
| 2026-12-19 | 설아 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v6`으로 올리고 비고에 v6 규칙(ⓐ 앞에 '약'이 없는 복용 금지 단정)을 적음 |
| 2026-12-20 | 유정 | 7-6 프롬프트 복용 시각: 오늘은 `routine_today()` 기준, 그날 일과 종류 시간표 행의 `adjusted_time ?? calculated_time`(#304 리뷰) |
| 2026-12-21 | 설아 | 6장 `verify_rules_v6` 비고에 #329 리뷰 반영 규칙(나이 조건, "~이라면·~다면", "분" 앞 숫자 제외, 가장 가까운 주제어 기준 음식 제외)을 적음 |
| 2026-12-21 | 설아 | 7-A `streak` 비고: 최장 연속 기록(`garden_profiles.longest_streak`)도 쉼표로 이어진 연속을 포함해 같은 기준으로 센다는 한 줄 추가(REQ-MED-024 비고와 맞춤, #327 리뷰. 문서만) |
| 2026-12-21 | 설아 | 7-G 발송 `url` 주소 모양을 `/?date=…&time=…`로 정하고 홈이 칸을 고르는 규칙 추가(프론트 구현과 맞춤) |
| 2026-12-21 | 유정 | 7-6 프롬프트: `meal_skipped` 회차는 회차 안내를 함께 넣음, 복용 시각은 '오늘 복용 시각', `meal_skipped` 안내에 약사·의사 확인 포함(#334 리뷰) |
| 2026-12-21 | 설아 | 7-A `GET /gardens/me`·7-D `GET /stats/me`의 오늘(`today`, 이번 달·올해, 순응도 기간)을 KST 날짜에서 `routine_today()`(4-10)로 바꿈(4-9 31번 '각자 바꿈'. 일과가 없으면 00:00~03:00은 어제) |
| 2026-12-21 | 설아 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v7`으로 올리고 비고에 v7 규칙(ⓑ "~류 약"·"~ 제제", ⓐ 복용 기간·양 제한)을 적음(#292 리뷰) |
| 2026-12-21 | 설아 | 6장 `verify_rules_v4` 비고: 상표명 줄기와 겹치는 보통 낱말(생활 낱말·검사 용어)을 한 번에 더 뺌. 버전은 그대로(12/14 회의 할 일) |
| 2026-12-21 | 설아 | 6장 `verify_guide()`·6-4 `check_full()`의 `rules_version`을 `verify_rules_v8`로 올리고 비고에 v8 규칙(처방 양 지키기·술이 든 다른 약 오탐 풀기)을 적음(생활습관 측정, `docs/verify_performance.md` 8장). #347 리뷰로 "넘겨서·초과하여" 꼴과 "드실 수 없어요"도 같이 봄 |
| 2026-12-21 | 민정 | 4-10 `POST /users/me/daily-routines/preview` 응답 회차에 `use_calculated_id` 추가: 새 계산을 고를 때 `use_calculated`에 넣을 id. 평일 행 조정값을 따르는 `weekend` 회차(새 행·지워질 행)는 같은 회차 평일 행 id(#338 설아 리뷰, 12/21 팀장 결정) |
| 2026-12-21 | 민정 | 4-10 '하루': 취침이 다음 기상보다 늦으면 경계를 다음 기상이 아니라 취침 시각으로(앞 날 취침 회차가 시각 전에 놓침이 되지 않게), 실제 복용 일시를 그날 일과로만 구하는 이유의 예시를 실제로 달라지는 경우로 바꾸고, 경계 뒤로 조정한 앞 날 회차의 한계 한 줄 추가(#335 설아 리뷰) |
| 2026-12-21 | 설아 | 5장 `GET /prescriptions` 약 카드·`GET /prescription-items` 에 `missed_doses`(끝난 약의 체크 안 한 기록 수, 놓친 약 안내), 약 상세 `doses[].schedule_id`·`is_adjusted`(시각 수정 화면, REQ-MED-010), 평일·주말 행을 둘 다 고치도록 `doses[].schedules` |
| 2026-12-21 | 유정 | 7-6 ④ 질문에 나온 복용 중이 아닌 약 `drugs` 원문 근거(상표명 사전 줄기, 최대 2개, ③ 범위 확인 포함), ③ 건강 관련 낱말 걷기·금연, `프로그램` 코딩 요청 범위 축소. 6-4·7-B·7-E `mask_text()`에 회원 이름(#299 후속) |
| 2026-12-21 | 유정 | 7-6 ④ 질문 속 약 찾기를 낱말 맨 앞·조사 기준으로 좁히고 일상 낱말 4개 제외, 먹는 약만 근거, ③ 건강 관련 낱말에 연고·파스·접종·백신 추가(실제 `drugs` 사전으로 질문 114개 점검) |
| 2026-12-21 | 유정 | 7-6 ④ 근거로 넣은 복용 중이 아닌 약의 제품명·성분명을 ⑥ `check_full()` 허용 약으로 넘김, 수출용 제품은 국내 제품이 없을 때만 선택, 6-4 `check_full()` 표 같은 내용(#345 리뷰) |
| 2026-12-21 | 설아 | 7-H 포인트·꽃 상점 추가(REQ-MED-022·023): 꽃 포인트 규칙(오늘 꽃만 5P, 지면 받은 만큼 빼기, 잔액 음수 허용), `GET /points/me`, `GET /shop/items`, `POST /shop/items/{flower_type_id}/purchase`, `PUT /gardens/me/next-flower`, 에러 `POINTS_NOT_ENOUGH`·`ITEM_ALREADY_OWNED`·`ITEM_NOT_AVAILABLE`. 5장 `GET /home`·7-A `GET /gardens/me`에 `point_balance`·꽃 종류(`flower_code`). 4장 `judge_flower()` `today` 인자는 8장 6번으로 민정·재경 확인 요청 |
| 2026-12-22 | 설아 | 7-H 포인세티아 11월 판매 예고와 구매 제한 반영 (#354) |
| 2026-12-22 | 민정 | 4-11 `PATCH /prescriptions/{prescription_id}`: 복용 일수를 바꾼 새 종료일이 오늘보다 앞이면 늘린 경우도 "오늘 이전에 끝나게 바꿀 수 없어요"(예전 "오늘 이전으로 줄일 수 없어요"), 약에 `prescription_item_id`만 보내면 422 `fields.items[0]` "고칠 내용을 보내 주세요"(#336 설아 리뷰) |
| 2026-12-22 | 유정 | 7-6 ④ [약 정보 근거]의 복용 중인 약 원문은 가린 질문에 이름이 나온 약만(없으면 모두), ⑤ 챗봇 `max_tokens` 1,000 → 2,000(12/21 t3.medium 챗봇 100명 측정, 설아 요청) |
| 2026-12-22 | 유정 | 7-7 생활습관 줄 고르기 `lifestyle_rules_v2`: 65세 이상 주제에서 용량·시험 결과만 적은 줄과 나이 조건이 아닌 "노인성 ○○" 줄 제외, 주의·증상·검사·상담을 말하는 줄은 유지(#264·#360 리뷰) |
| 2026-12-22 | 재경 | 7-A `GET /gardens/me` 쿼리 설명: `streak` 계산을 위해 오늘까지 전체 기록을 날짜별로 집계하고 쉼표 날 조회 한 번 추가(REQ-MED-018, #358 리뷰) |
| 2026-12-22 | 유정 | 7-1 `how_to_take`에 `skipped_meals` 추가: 오늘 일과에서 먹지 않는 끼니의 회차(`meal_skipped`) 끼니, D-2 약사·의사 확인 안내(#334 리뷰) |
| 2026-12-22 | 설아 | 7-G 파트너 미복용 알림(NOTI-006): 공통 규칙·에러 코드 7개, `POST /kakao-consents`, `POST /partner-invites`, `GET /partner-invites/{token}`, `POST /partner-invites/{token}/accept`, `GET /partner-links/me`, `DELETE /partner-links/{id}`, `[내부] send_partner_alerts()`. 8장 7번에 파트너 쪽 API 예외 목록·워커 cron 확인 요청(민정) |
| 2026-12-22 | 설아 | 1-1 `PROFILE_REQUIRED` 예외 API에 파트너 쪽 API 3개 추가(민정 구역, 12/22 팀장 결정으로 고치고 8장 7번 리뷰 요청). 7-G 친구 찾기에서 `allowed_msg` 조건 빼기(카카오가 더 이상 쓰지 않음), 받는 사람 한 명일 때 실패가 에러 응답으로 오는 경우 추가(카카오 공식 문서) |
| 2026-12-22 | 설아 | 7-G `send_partner_alerts()`에 메시지 링크 웹 도메인 등록, 파트너가 '친구 목록에 나를 보여주기'를 끈 경우 추가(12/22 실기기 시험) |
| 2026-12-22 | 설아 | 4장 `GET /users/me`에 `is_partner`(NOTI-006): 파트너 간단 가입 회원을 추가 정보 입력 대신 파트너 화면으로 보내기 위함(민정 리뷰 요청) |
| 2026-12-23 | 설아 | 1-1 `PROFILE_REQUIRED` 예외에 `DELETE /users/me` 추가, 7-F `DELETE /users/me` 인증을 `get_logged_in_user`로 바꾸고 탈퇴 때 열린 파트너 연결 `ended`(파트너 간단 가입 회원도 탈퇴, #356 민정 리뷰) |
| 2026-12-23 | 설아 | 7-D 월간·연간 통계에 대표 꽃 코드 `representative_flower_code` 추가 (REQ-MED-021) |
| 2026-12-23 | 설아 | 7-G `POST /push-subscriptions`: 푸시 호스트 허용 목록(SSRF, 호스트 문자 확인 #366 리뷰), 같은 `endpoint` 동시 요청은 먼저 만든 행을 바꾸고 200. `send_dose_pushes()`는 허용 목록 밖 구독을 보내지 않고 지움(#331 리뷰) |
| 2026-12-23 | 재경 | 4장 `[내부] judge_flower()`에 `garden_profiles.longest_streak` 전체 재계산·저장 및 관련 테이블 추가(REQ-MED-018, #368) |
| 2026-12-23 | 유정 | 7-1 `how_to_take`에 `unconfirmed_dose_nos` 추가: 끼니나 복용법을 모르는 회차 번호, D-2에서 일부 회차만 모를 때도 확인 안내(#359 리뷰) |
| 2026-12-24 | 유정 | 7-6 ④ 비고: 생활 지침 검색 실패·2초 초과 시 약 근거만으로 답변(12/15 회의 결정) |
| 2026-12-24 | 유정 | 7-6 ④ 생활 지침 검색을 하이브리드(임베딩 + 키워드)로 변경, 한쪽 검색 실패·1.5초 초과 시 다른 쪽 결과만 사용 (REQ-GUIDE-003, 12/18 멘토링, #372 리뷰) |
| 2026-12-24 | 유정 | 1-3·7-6 `emergency` 행과 7-6 비고: 하루 한도·데모 전체 상한을 넘은 응급 질문에는 119·109 안내만 보냄(LLM 미호출, 차감 안 함), 60초가 지나 `failed`가 된 질문도 차감 안 함(한도 검사 전에 모든 대화방에서 처리). 7-5-2 비고: 안내만 보낸 답변은 `content`가 빈 값 (REQ-CHAT-004·006, #261·#373 리뷰) |
| 2026-12-24 | 설아 | 7-2-1 가이드 다시 만들기 버튼 표시 위치에 완성된 생활습관 탭 추가(와이어프레임 D-2, #361 리뷰). 요청·응답과 횟수 제한은 동일 |
| 2026-12-24 | 설아 | 7-6 에러에 `RATE_LIMITED`(429, 하루 50개·데모 10개)와 비고에 차감 규칙·동시 요청 때 한도를 넘을 수 있는 점·`DEMO_LIMITS_OFF` 예외 추가(REQ-CHAT-006, #261·#373 리뷰) |
| 2026-12-24 | 설아 | 7-H 연속 기록 보너스(`streak_bonus`)와 연속 기록 해금(난초 5일·소나무 분재 10일)은 구현하지 않고 계획만 남김(12/23 팀장 결정, REQ-MED-018 비고) |
| 2026-12-27 | 유정 | 7-4 비고: 추천 질문 구성(약 이름 질문 2개 + 공통 질문 1개), 질문에 넣지 않는 약, 기본 질문 3개 문구 추가. 응답 예시 문장의 조사 삭제. 요청·응답은 동일 (REQ-CHAT-001) |
| 2026-12-28 | 재경 | `GET /admin/server-logs` 및 `403 ADMIN_REQUIRED` 추가, `server_logs` DB 저장·워커 실패·30일 보관 반영 (REQ-NFR-010 확장, #387) |
| 2026-12-28 | 유정 | 7-6 프롬프트: 끼니나 복용법을 모르는 회차는 회차 번호를 함께 넣음(7-1 `unconfirmed_dose_nos`와 같은 기준, #369 리뷰) |
| 2026-12-28 | 유정 | 7-6 ④: 병원·약 낱말과 일상 낱말뿐인 질문은 생활 지침 검색을 하지 않음(관련 없는 `sources` 표시 방지). 음식을 묻는 질문은 검색 |
| 2026-12-29 | 유정 | 7-6 ④: 복용 중이 아닌 약을 성분명으로도 찾음, 약 이름과 처방·복용·부작용·효능 낱말뿐인 질문은 생활 지침 검색을 하지 않음. ⑤ 프롬프트 `chat_v2`: 근거에 있는 복용 중이 아닌 약은 근거로 답변 |
| 2026-12-29 | 유정 | 7-6 ④: [약 정보 근거]에 성분명 추가, 질문의 약 이름 뒤 한글 용량 단위 허용, 약 이름 없는 약 질문도 생활 지침 검색을 하지 않는 이유 추가, 약을 찾은 질문의 검색 제외 낱말 추가. ⑤ `chat_v2`: 근거가 모두 없는 약 질문은 약 이름을 되물음(#396 리뷰). ④ 복용 중이 아닌 약의 근거에서 `사용법` 제외, 성분명 앞부분만 쓴 낱말은 약으로 찾지 않음 |
