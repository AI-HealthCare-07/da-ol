# ARCHITECTURE.md — 다올 시스템 구조와 결정 이유

> 시스템이 **어떤 조각으로 이루어져 있고, 왜 그렇게 정했는지** 적는 문서입니다. 기준은 **12/23 첫 배포 목표 구조**(11/27 회의 결정)입니다.
> 레포의 배포 틀 중 아직 남은 작업은 [6. 아직 할 일·정할 것](#6-아직-할-일정할-것)에 적었습니다.
> 그림으로 보기: [`docs/planning/다올_목표_아키텍처.html`](docs/planning/다올_목표_아키텍처.html), [`docs/planning/다올_목표_기술스택.html`](docs/planning/다올_목표_기술스택.html)

## 1. 한눈에 보기

```mermaid
flowchart LR
    U[사용자<br/>Chrome · 모바일 360px] -->|HTTPS| N[Nginx<br/>daol.site :443]
    subgraph EC2["AWS EC2 · Docker Compose (80/443만 공개)"]
        N -->|정적 파일| FE[React 빌드<br/>Vite · three.js]
        N -->|/api/ 프록시| API[FastAPI<br/>uvicorn workers 3]
        API -->|BackgroundTasks| BG[OCR 파이프라인<br/>가이드 생성]
        API --> DB[(PostgreSQL 16<br/>+ pgvector)]
        BG --> DB
        CL[정리 작업<br/>10분마다 · 같은 이미지] --> DB
        CB[Certbot] -.인증서.-> N
    end
    API -->|원본 업로드·읽기| S3[(Amazon S3<br/>처방전 원본)]
    CL -->|만료 파일 삭제| S3
    API -->|OAuth| K[카카오]
    BG -->|페이지 이미지| OCR[CLOVA OCR]
    BG -->|구조화·가이드| LLM[Claude API]
    API -->|챗봇 SSE| LLM
    API -->|질문 임베딩| EMB[OpenAI Embeddings]
    PD[식약처 공공데이터] -.drugs 적재.-> DB
```

## 2. 구성 요소

| 구성 요소 | 기술 | 하는 일 |
| --- | --- | --- |
| 프론트 | React 19, Vite, TypeScript, Tailwind v4, three.js | 화면(A~F). 빌드 파일을 nginx가 내보냄. API는 상대 경로 `/api/v1/...` |
| 웹 서버 | Nginx + Certbot(Let's Encrypt) | HTTPS, 프론트 정적 파일, `/api/` → FastAPI 프록시. 업로드 30MB, SSE 대기 시간 |
| API 서버 | FastAPI, Tortoise ORM(aerich), Pydantic | `/api/v1` 라우터(auth·user·scan·drug·prescription·intake·home·guide·chat). 인증·에러 형식 공통 처리 |
| 백그라운드 작업 | FastAPI BackgroundTasks | OCR 파이프라인(`run_scan_job`), 가이드 생성(`run_guide_generation`) |
| 정리 작업 | API와 같은 이미지, 별도 compose 서비스 | 10분마다 만료된 처방전 원본 삭제·미확정 문서 만료(`run_cleanup`), 만료·무효화된 지 30일 지난 리프레시 토큰 행 삭제(#51) |
| DB | PostgreSQL 16 + pgvector | 서비스 데이터 + RAG 문서 조각 벡터 검색을 한 DB에서 |
| 파일 저장 | `FileStore` (로컬 폴더 / S3) | 처방전 원본. 로컬 개발은 폴더, 배포는 S3 |
| 외부 API | 카카오 OAuth, CLOVA OCR(General V2), Claude API(개발 `claude-haiku-5-5`), OpenAI `text-embedding-3-small`, 식약처 e약은요·의약품 허가정보 | 로그인, 글자 인식, 구조화·가이드·챗봇, 임베딩, 약 정보 |
| CI/CD | GitHub Actions, Docker Hub, `scripts/deployment.sh` | PR마다 ruff 검사·포맷·pytest(pgvector). 개발자 PC에서 amd64 이미지 build & push → EC2에서 compose pull |

## 3. 주요 흐름

### 처방전 등록 (시나리오 1, 4~7단계)

1. `POST /scans`: 파일 검사(크기·형식·암호·손상·페이지 수) → PDF는 페이지 이미지로 펼침(무거운 작업이라 별도 스레드, #94) → `FileStore`에 원본 저장 → BackgroundTasks로 OCR 시작
2. OCR 파이프라인(`run_scan_job`): 페이지 이미지를 CLOVA OCR로 보내 줄 단위 글자를 받음 → 받자마자 `mask_lines()`로 개인정보 가림 → Structurer(Claude, 프롬프트 `parse_document_v1`, #102)로 약·용량·복용법 구조화 → 규칙 사전(`RuleInstructionParser`)으로 복용 조건 변환 → 공공데이터 `drugs`와 약 매칭. 프론트는 `GET /scans/{id}`를 2초마다 확인
3. 회원이 확인·수정 후 `POST /scans/{id}/confirm` → `create_prescription()`이 처방 저장 → **규칙 기반** 시간표 계산 → 복용 기록 생성 → 가이드 생성 시작 → 원본 삭제
4. 확정하지 않은 원본은 3시간 뒤 정리 작업이 삭제

### 가이드 생성

처방이 확정되면 복약 가이드와 생활습관 가이드를 따로, 동시에 만듭니다(명세 7-7).

- **입력**: 복약 가이드는 `get_confirmed_prescription()`(확정 처방 + 회차별 조건) + 건강 프로필 + RAG 근거. 생활습관 가이드는 RAG 대신 **지금 먹는 약의 주의사항(`drugs.precautions`)에서 건강 프로필에 맞는 항목만** 골라 넣습니다(11/27 회의).
- **검증**: Claude로 생성 → `verify_guide()`(`kind="medication"` / `"lifestyle"`)가 처방과 숫자 대조·빠진 약·금지 표현 검사 → **통과한 것만** 저장·표시.
- **걸린 항목**: 복약 가이드는 공공데이터 기본 문장으로 바꾸고, 생활습관 가이드는 그 항목을 뺍니다(`completed_with_replacements`). LLM 오류·30초 초과는 실패 + 다시 시도.

### 챗봇

질문 → `mask_text()` → 응급·처방 변경 질문 먼저 판별(응급 안내를 AI 답변보다 먼저) → 근거 검색 → Claude 답변을 SSE로 흘려 보냄 → 답변 검사. 근거 검색 방식은 GUIDE-003(키워드 + 임베딩 → 재정렬 → 상위 5개)이 기준이고, 1차에 어디까지 넣을지는 RAG를 구현하면서 시간·품질을 보고 정합니다(박유정).

## 4. 결정 기록

> 형식: 무엇을 정했나 / 왜 / 고르지 않은 안 / 다시 볼 때. 발표 질문 대비용입니다.

### D1. 모놀리식: EC2 한 대 + Docker Compose

- **정한 것**: 서비스를 나누지 않고 EC2 한 대에서 nginx·FastAPI·PostgreSQL을 compose로 띄웁니다.
- **왜**: 5명이 6주 안에 만드는 MVP이고, 기능끼리 같은 DB 테이블(처방·복용 기록)을 많이 나눠 씁니다. 운영진 배포 가이드·레포 배포 틀도 이 구조입니다. 서버를 나누면 비용·배포·장애 지점이 늘어납니다.
- **고르지 않은 안**: MSA(서비스별 서버), 관리형 DB(RDS) — 비용과 관리 부담 대비 MVP에서 얻는 게 적음(2주차 멘토링).
- **무거운 작업**: OCR·LLM은 외부 API 호출이라 서버는 기다리기만 하고, PDF 그리기처럼 CPU를 쓰는 일은 별도 스레드에서 돌려 다른 요청이 멈추지 않게 합니다(#94).
- **알려진 한계**: 서버 한 대라 EC2가 멈추면 서비스 전체가 멈추는 단일 장애점입니다. DB 백업 방식은 [6장](#6-아직-할-일정할-것)에서 정합니다.
- **사양·비용**: 모델을 서버에서 돌리지 않고 API로만 호출하므로 운영진 가이드상 t3.micro~t3.medium 권장 범위입니다. 같은 서버에 DB·uvicorn 프로세스 3개·PDF 처리가 있어 **t3.medium(2 vCPU, 4GB)으로 시작**하고 12/9 메모리 측정으로 확정합니다. 비용은 새 계정 크레딧(20만) 안에서 쓰고, 부족하면 운영진과 상의합니다.
- **메모리 측정(12/3, #66)**: uvicorn 프로세스 3개 기본 약 0.35~0.42 GiB, 가장 무거운 PDF 10쪽 3건 동시에 최대 0.8 GiB. DB·OS까지 더해도 약 2 GiB 이하로 추정해 t3.medium 유지를 제안합니다(12/9 확정). 자세한 숫자: [`docs/memory_measurement.md`](docs/memory_measurement.md)
- **다시 볼 때**: 무거운 작업(OCR·LLM)만 떼어 내야 하면 D3의 AI 워커로 먼저 분리합니다.

### D2. nginx가 프론트까지 내보냄 (Vercel 안 씀)

- **정한 것**: 프론트 빌드 파일도 EC2의 nginx가 내보내고, `/api/`만 FastAPI로 넘깁니다. (11/27 안건 1)
- **왜**: 30MB 업로드·챗봇 SSE가 Vercel 프록시를 통과하는지 걱정할 필요 없이 nginx 설정으로 직접 해결합니다. 화면과 API가 같은 주소라 쿠키가 퍼스트파티이고 CORS 설정이 필요 없습니다. 멘토님도 Vercel 비추천.
- **고르지 않은 안**: Vercel + rewrites(원래 계획), Vercel·EC2 두 주소 직접 호출(CORS credentials 필요).
- **바뀌지 않는 것**: 프론트 상대 경로 `/api/v1/...`, 쿠키 `SameSite=Lax`·호스트 전용, 카카오 Redirect URI `https://daol.site/auth/kakao/callback`.
- **구현**: `frontend/Dockerfile`이 빌드 파일을 담은 nginx 이미지(`web-버전` 태그)를 만들고, 설정(`infra/nginx/prod_http.conf`·`prod_https.conf`)은 compose에서 붙입니다. 화면 주소로 새로고침해도 뜨게 없는 주소는 `index.html`로 보내고, 챗봇 SSE가 끊기지 않게 `/api/` 응답 대기 시간을 300초로 늘렸습니다. 카카오 값은 Vite가 빌드 시점에 넣으므로 `deployment.sh`가 `.prod.env`의 `KAKAO_REST_API_KEY`·`KAKAO_REDIRECT_URI`를 빌드 인자로 넘깁니다.

### D3. AI 워커·Redis는 첫 배포에서 뺌 (12/9 재결정)

- **정한 것**: OCR·가이드 생성은 FastAPI BackgroundTasks로 돌리고, `ai-worker`·`redis`는 compose에서 뺍니다. (11/27 안건 2)
- **왜**: 지금 두 서비스를 쓰는 코드가 없고(`ai_worker/`는 템플릿), 1차 요구사항에도 없습니다(비동기 처리 NFR-002는 2차). BackgroundTasks는 서버가 재시작되면 돌던 작업이 사라지는 대신, 시간이 지난 작업을 실패로 바꾸고 회원이 다시 시도하게 합니다. OCR은 구현됨(조회할 때 90초가 지났으면 실패 처리), 가이드(30초)는 같은 방식으로 구현 예정입니다.
- **멘토님 의견**: AI 작업이 API 서버 메모리를 차지해 다른 요청까지 같이 죽는 걸 막으려면 워커 분리가 좋고, "아키텍처까지 고려했다"는 어필도 됨. 그래서 **무조건 빼지 않고**, 로컬에서 `docker stats`로 OCR·가이드 생성 중 메모리를 재서 12/9까지 AI 워커 여부와 uvicorn 프로세스 수를 정합니다.
- **측정 결과(12/3, #66)**: OCR·LLM 단계는 외부 API를 기다리기만 해서 메모리가 거의 늘지 않았고(사진 1건 +15 MiB), 메모리·CPU를 쓰는 건 `POST /scans` 요청 안의 PDF 그리기였습니다(워커를 나눠도 API 서버에 남음). 그래서 **1차는 AI 워커를 두지 않고 uvicorn 프로세스 3개를 유지**하자고 제안합니다. 가이드 생성은 아직 LLM을 부르지 않아 재지 못했습니다(박유정, LLM 연결 뒤 측정). 자세한 숫자: [`docs/memory_measurement.md`](docs/memory_measurement.md)
- **옮기는 길**: `run_guide_generation(guide_id)`, `run_scan_job()`을 그대로 워커에서 부르면 되도록 함수 단위로 나눠 둠(명세 7-7).
- **Redis**: 캐싱(NFR-013, 2차)은 Redis 없이 DB 칸으로 만들었습니다(12/11). Redis는 시맨틱 캐시처럼 DB로 어려운 캐시가 필요해질 때 다시 검토합니다.
  - 복약 가이드를 만들 때 입력 해시(`guides.input_hash`: 프롬프트 버전·모델·가이드 내용 규칙 버전·약 순서대로 약과 공공데이터 원문)를 저장하고, 같은 해시로 검증까지 통과한(`completed`) 가이드가 있으면 LLM을 부르지 않고 그 내용을 다시 씁니다(`app/services/guide_cache.py`). 대체(`completed_with_replacements`)는 그 처방의 검증 결과가 섞여 있어서 다시 쓰지 않습니다.
  - 용량·횟수·날짜와 회원 정보는 키에 넣지 않습니다(가이드 문장에 들어가지 않음). 그래서 회원 구분 없이 다시 쓰고, 다시 쓰기 전에 지금 처방으로 검증해 실패 사유가 하나라도 있으면 버리고 LLM으로 새로 만듭니다.
  - '다시 만들기'(GUIDE-005, 아직 없음)는 만들 때 `run_guide_generation(..., use_cache=False)`로 불러 캐시를 거치지 않게 합니다. 일관성 평가는 캐시 없이 생성한 결과로 합니다([`docs/consistency.md`](docs/consistency.md)).

### D4. 처방전 원본: FileStore(로컬/S3) + 10분 정리 작업

- **정한 것**: 저장 위치를 설정 값으로 고르는 `FileStore`(저장·읽기·삭제). 로컬 개발은 폴더, 배포는 S3(운영진 가이드: 새 계정 크레딧 안에서 사용)를 쓰고, S3 접근은 오래 쓰는 접근 키를 `.env`에 두지 않기 위해 **EC2 IAM 역할**(버킷 `s3:ListBucket`, 객체 `s3:PutObject`·`GetObject`·`DeleteObject`, 컨테이너 접근용 IMDSv2 홉 제한 2)을 씁니다. (11/27 안건 3, 12/7 확정)
- **왜**: 원본은 확정 즉시, 미확정이어도 3시간 뒤 지우는 임시 파일입니다(NFR-004). S3여도 원본은 공개 주소로 주지 않고 인증된 API(`GET /scans/{id}/pages/{no}/image`, `no-store`)로만 내려줍니다.
- **정리 작업을 따로 둔 이유**: uvicorn이 프로세스 3개라 FastAPI 안에서 돌리면 같은 작업이 세 번 돕니다. 같은 이미지로 정리 작업만 도는 compose 서비스를 따로 둡니다. 진입점은 `python -m app.jobs.cleanup`(compose `cleanup` 서비스, #105)이고, 실패해도 에러 종류만 남기고 다음 주기에 다시 시도합니다. 로컬 폴더 저장소는 `fastapi`와 같은 볼륨(`upload_volume`)을 씁니다.
- **업로드 기준**: 파일 1개 10MB, 합계 30MB, 10장. 프론트가 올리기 전에 사진 크기를 줄입니다.
- **저장 위치**: 올린 묶음마다 `scans/{무작위 32자}/` 폴더 하나(문서 번호는 행을 만든 뒤에 생겨서 폴더 이름에 안 넣음). 원본 삭제는 `document_pages`에 적힌 경로를 하나씩 지웁니다(`app/services/scan_files.py`, #65).

### D5. 토큰 인증

| 항목 | 방식 |
| --- | --- |
| 로그인 | 카카오 OAuth 인가 코드 → 서버가 카카오 회원번호로 회원 찾기/만들기. 로그인 시작 때 만든 `state` 값을 돌아올 때 대조해 **로그인 CSRF를 막음**(`frontend/src/shared/lib/kakao.ts`) |
| 액세스 토큰 | JWT(HS256), 30분. 응답 본문으로 받고 **프론트 메모리에만** 둠(localStorage 안 씀 → 새로고침·다른 탭에 남지 않아 오래 두고 쓰는 탈취를 줄임. XSS 자체는 React 기본 이스케이프로 막음) |
| 리프레시 토큰 | JWT가 아닌 무작위 문자열(48바이트), 14일. **HttpOnly; Secure; SameSite=Lax; Path=/api/v1/auth** 쿠키 → 자바스크립트로 읽을 수 없고, 인증 주소로만 전송 |
| 서버 저장 | 리프레시 토큰 원문은 저장하지 않고 SHA-256 해시만 `refresh_tokens`에 저장 → DB가 새도 토큰을 쓸 수 없음 |
| 행 정리 | 만료(`expires_at`)되거나 무효화(`revoked_at`)된 지 30일 지난 행을 정리 작업(D4)이 10분마다 지움. 바로 지우지 않는 이유는 무효화된 토큰 재사용 감지(회원 토큰 전체 무효화)를 그동안 유지하기 위해서 (#51) |
| 재발급 | 쓸 때마다 새 토큰으로 바꾸고 옛 토큰은 무효화(회전). **이미 무효화된 토큰이 다시 오면 탈취로 보고 그 회원의 모든 토큰을 무효화** |
| 새로고침 | 메모리의 액세스 토큰은 사라지므로 쿠키로 `POST /auth/refresh` → 새 액세스 토큰 |
| 로그아웃 | 이 기기의 리프레시 토큰만 무효화 |
| 접근 권한 | 다른 회원의 데이터는 403이 아니라 **404** (데이터가 있는지조차 숨김, NFR-003) |
| 비밀키 | JWT 서명 키·외부 API 키는 `envs/.prod.env`에만 두고 커밋하지 않음(AI 도구의 `.env` 읽기도 차단, AGENTS.md) |

- **알려진 한계**: 탭 두 개가 같은 리프레시 토큰으로 **동시에** 재발급을 요청하면, 두 번째 요청이 탈취로 판단돼 정상 회원도 로그아웃됩니다. 짧은 유예 시간을 둘지 12/2 멘토링에서 묻고 정합니다.

### D6. PostgreSQL 하나로 서비스 DB + 벡터 DB

- **정한 것**: RAG 문서 조각의 임베딩도 `pgvector`로 같은 DB에 둡니다.
- **왜**: 근거 문서가 약 정보 위주로 규모가 작고, 별도 벡터 DB를 두면 서비스가 하나 더 늘어납니다(D1). 근거 출처를 `drug_id`로 서비스 데이터와 바로 연결할 수 있습니다.

### D7. LLM은 "말"만, 숫자는 규칙으로 + AI 검증

- **정한 것**: 복용 시각 계산·복용 조건 변환은 규칙 기반. LLM은 문서 구조화·가이드 문장·챗봇 답변에만 씁니다. 가이드는 `verify_guide()`를 통과해야 보여 줍니다.
- **왜**: 약 먹는 시각은 같은 처방이면 항상 같아야 하고 틀리면 위험합니다. LLM이 만든 글은 처방에 없는 약·틀린 숫자·복용 중단 권유가 섞일 수 있어서 처방과 대조하는 단계를 둡니다.
- **검증 사전** (12/10, NFR-014): 처방에 없는 상표명(예: 타이레놀)을 잡으려고 `verify_guide()`에 `drugs` 제품명 줄기를 넘깁니다. 검증은 규칙만 쓰고 DB를 부르지 않게 두고, 사전은 `load_drug_names()`가 처음 한 번 읽어 서버 메모리에 둡니다(약 3.5만 건, drugs는 사전 적재라 실행 중 바뀌지 않음).
- **장애·과사용**: LLM이 응답하지 않거나 시간을 넘기면 공공데이터 기본 약 정보 + '다시 시도'를 보여 줍니다. 호출 제한을 넘으면 429 `RATE_LIMITED`.
- **비용**: Claude 크레딧은 1인당 월 $20(NFR-006), 팀 5명이라 월 $100입니다. 80% 주의·100% 제한은 운영진 요금 관리 가이드 기준이고(11/27 회의 안건 8), 팀 채널 80% 알림은 2차입니다. 필요한 줄만 넣고 `max_tokens`를 정하며, 프롬프트 캐싱은 2차입니다.
- **모델**: 개발은 `claude-haiku-5-5`. NFR-006에는 배포 기간 Sonnet으로 적혀 있지만, 11/27 회의에서 고도화 주간에 Haiku·Sonnet을 비교해 정하기로 했습니다. 정해지면 NFR-006도 함께 고칩니다.
- **사용량 확인**: LLM·임베딩 호출마다 기능·모델·입출력 토큰·응답 시간·성공 여부를 `llm_call_logs`에 남겨 사용량을 확인합니다(NFR-006, #106). 질문·처방 내용 같은 개인정보는 남기지 않습니다.
- **공용 호출 모듈** (12/1, #102): Claude 호출은 `app/core/llm/`을 거칩니다. 처방 인식·가이드·챗봇이 같이 씁니다.
  - `client.py`의 `LlmClient`가 하는 일
    - 동시 호출 수 제한(`LLM_MAX_CONCURRENCY`)
    - SDK 재시도(`LLM_SDK_MAX_RETRIES`)와 호출당 시간 제한(`LLM_TIMEOUT_SEC`)
    - `llm_call_logs` 기록. `prompt_version_id`를 항상 채우고, 프롬프트가 등록되지 않았으면 부르지 않습니다.
  - 에러 종류(거절·최대 토큰·빈 응답·API 오류)는 `llm_call_logs`에 칸을 두지 않습니다. 앱 로그에 종류 이름만 남깁니다(12/1 결정).
  - 프롬프트 본문은 `app/core/llm/prompts/{kind}_{version}.md` 파일로 둡니다. 등록은 `scripts/llm/register_prompts.py`로 배포·로컬 준비 때 합니다(API 명세서 7-7). 같은 버전의 본문이 바뀌면 등록이 실패하므로 새 버전 파일을 만듭니다.
- **Temperature를 보내지 않음** (12/1, #102): `claude-haiku-5-5`(그리고 현재 API 버전의 모든 모델)는 기본값이 아닌 `temperature`를 보내면 400 에러를 냅니다. 그래서 NFR-017의 "Temperature 0.1~0.2 고정"은 지킬 수 없고, `prompt_versions.temperature`는 기본값을 기록만 합니다.
  - 출력 일관성은 대신 이렇게 지킵니다: structured outputs(JSON 스키마)로 형식을 고정하고, 프롬프트를 버전으로 고정합니다.
  - NFR-017 문구를 고칠지는 팀이 정합니다(담당 박유정).

### D8. 개인정보

처방전에는 이름·주민등록번호·병원 정보가 들어 있어서, 데이터가 어디로 가는지 그대로 적습니다.

| 단계 | 어디로 | 가림 여부 |
| --- | --- | --- |
| 업로드 직후 | S3(배포) / 로컬 폴더(개발)에 **원본** 저장 | 글자는 원본 그대로. 사진은 EXIF(위치·기기 정보)를 지운 뒤 저장(#201). 확정 즉시, 미확정이어도 3시간 뒤 삭제. 화면에는 인증된 API로만 내려줌(D4) |
| 글자 인식 | 페이지 이미지를 **CLOVA OCR(네이버 클라우드)로 전송** | 글자는 원본 그대로 — 읽어야 해서 가릴 수 없음. 저장소와 같은 EXIF 지운 사진을 보냄(#201) |
| 인식 이후 (OCR 줄) | DB(`medical_documents.masked_lines`·`parsed_result`) 저장, Claude(구조화)로 전송 | `mask_lines()`로 이름·주민등록번호·환자번호·면허번호·연락처·이메일을 가린 뒤에만. 규칙은 `mask_text()`와 같고, 두 줄로 나뉜 값(`연락처: 010-` / `0000-0000`)까지 가림. 문서 주인의 `User.name`이 있으면 표지 없이 어디에 나와도 가림(#165) |
| 확정·만료 후 | `medical_documents` | `parsed_result`·`masked_lines`를 비움 (만료는 #96 구현, 확정은 #103) |
| 챗봇 질문 | DB 저장, Claude로 전송 | `mask_text()`를 거친 뒤에만 |

- **이름 가리기**: 이름은 '성명:'처럼 이름표가 있거나 '○○○ 님 귀하'처럼 호칭이 붙을 때 가립니다. 종이를 90° 돌려 찍으면 이름이 혼자 한 줄이 되거나 단어 순서가 뒤집혀 이 방식으로는 못 잡아서(#165), 문서 주인의 `User.name`이 있으면 OCR 글자 어디에 나오든 공백을 무시하고 한 번 더 가립니다(12/08 PR #198 리뷰, 팀장 결정. NFR-004가 정확도보다 먼저). 두 글자 미만 이름은 쓰지 않습니다.
- **사진 EXIF 지우기**(12/9, #201): 아이폰 사파리에서 사진 앱으로 고른 사진에 위치(GPS) EXIF가 그대로 남아, 3시간 동안 저장되고 CLOVA로도 나갔습니다. 처방전 사진에 위치가 필요한 곳이 없어서 **일부 태그만 고르지 않고 EXIF를 모두 지웁니다**(PR #198 리뷰, 팀장 결정).
  - `prepare_pages`(`app/services/scan_upload.py`)가 jpg·png를 열어 `ImageOps.exif_transpose()`로 먼저 세우고 EXIF·글자 묶음 없이 다시 저장합니다(JPEG `quality=95`). 방향 정보도 같이 지워지므로 세우지 않으면 아이폰 세로 사진이 누운 채 저장·인식됩니다. 이 바이트를 저장소 저장과 CLOVA 전송에 같이 씁니다. PDF는 새로 그린 PNG라 그대로입니다.
  - 색 정보(ICC, 아이폰은 Display P3)는 위치가 없고, 빠지면 확인 화면 사진 색이 바래서 남깁니다.
  - `file_hash`·`file_size_bytes`는 **받은 원본 바이트 기준**입니다. Pillow 버전·저장 설정이 바뀌어도 같은 사진이 같은 해시가 되어야 같은 사진 다시 올리기 감지(2차)에 쓸 수 있기 때문입니다. 해시는 DB에만 있고 원본 바이트는 저장하지 않습니다.
  - 정확도: OCR 측정 4-5에서 "세운 픽셀 + EXIF 없음" 사진은 정면 사진과 같은 결과였습니다(`docs/ocr_field_accuracy.md`).
  - 비용: 사진을 픽셀로 풀어 다시 압축하므로 `POST /scans` 요청 안에서 아이폰 원본 1장에 약 0.3초, 약 +190 MiB를 씁니다. 업로드는 스레드에서 돌아 동시 요청 수만큼 겹쳐서(동시 5개 +936 MiB), **프로세스 안에서 한 번에 1장만** 다시 저장하고 `app/Dockerfile`에 `MALLOC_ARENA_MAX=2`를 둡니다. 그러면 동시 요청 수와 상관없이 프로세스당 최대 약 +375 MiB이고, 동시 요청은 차례로 처리됩니다(동시 10개면 약 3.6초, `docs/memory_measurement.md` 3-5).
  - JPEG 주석(COM)은 Pillow가 원본 것을 다시 쓰므로 `comment=b""`로 따로 지웁니다.
- **알려진 한계**: `User.name`이 NULL인 회원(추가 정보 입력 전)이나 회원과 다른 이름(가족 처방), OCR이 잘못 읽은 이름(`김다울`)은 이름표가 없으면 가려지지 않은 채 Claude(구조화)로 갈 수 있습니다.
- '암호화' 표시 칸은 공용 함수 `app/core/crypto.py`(AES-256-GCM)로 저장합니다(NFR-004, ERD 공통 규칙). `medical_documents.parsed_result`·`masked_lines`는 적용했고(#104), `document_pages.ocr_text`는 같은 내용이 `masked_lines`에 있어 저장하지 않되 평문이 있으면 앱 시작 확인이 막고 `scripts/encrypt_scan_rows.py`가 암호화합니다(#125). 건강 프로필(`allergies`, `condition_text`)·챗봇 질문(`chat_messages.content`)도 같은 함수(`encrypt_text`/`decrypt_text`)를 씁니다. 키는 환경 변수 `DATA_ENCRYPTION_KEY`(32바이트 base64, `.env`·배포 환경에만)이고, 키가 없거나 형식이 틀리거나 저장된 값을 풀 수 없으면 앱이 시작하지 않습니다. 암호화한 칸은 검색·비교·정렬에 쓸 수 없습니다.
- DB·FastAPI 포트는 서버 밖으로 열지 않고 nginx 80·443만 공개합니다.

### D9. DB 마이그레이션

- aerich(Tortoise) 사용. 11/27 이후 칸·테이블 추가는 배포 전이어도 **새 마이그레이션 파일**로 합니다(init 파일 수정 금지). 번호가 겹치면 나중에 머지되는 쪽이 다시 생성합니다. (11/27 안건 6)
- ERD는 `docs/planning/daol_erd.dbml`(전체), `daol_erd_phase1.dbml`(1차), `daol_erd_phase2.dbml`(1·2차)을 함께 관리합니다(AGENTS.md 3장).

### D10. 외부 서비스를 고른 이유

| 서비스 | 이유 |
| --- | --- |
| CLOVA OCR | 한글 처방전·약봉투 인식, 운영진 제공 키. 칸별 정확도는 문서로 정리(이채민, 12/11). 멘토님 권고로 다른 OCR과 비교해 보니 테스트 처방 13건 칸별 정확도가 CLOVA 100%, Claude Haiku 5.5(이미지 입력) 92.7~96.6%, PaddleOCR 86.7%(실행 실패 포함 80.9%)로 CLOVA를 유지함(Haiku는 약 이름을 비슷한 글자로 바꿔 적고 신뢰도를 주지 않음, PaddleOCR은 로컬·무료지만 약 이름 오인식·약봉투 사진 실행 실패, [`docs/ocr_service_comparison.md`](docs/ocr_service_comparison.md), #68). **고르지 않은 안**: VLM(처방전 이미지를 LLM에 바로 보내기) — 원본 이미지가 가리기 전에 LLM으로 가서 D8의 "가린 뒤에만 Claude로" 원칙과 맞지 않음 |
| Claude API | 운영진 제공 키·예산. 개발은 Haiku, 배포 모델은 고도화 주간에 Haiku·Sonnet 비교 |
| OpenAI Embeddings | Anthropic은 자체 임베딩 모델을 제공하지 않습니다([Anthropic 문서](https://platform.claude.com/docs/en/build-with-claude/embeddings)). 운영진 OpenAI 키는 `text-embedding-3-small`만 허용해서(NFR-006 비고) 이 모델의 길이(1536)에 맞춰 `rag_chunks.embedding`을 `vector(1536)`으로 만들었습니다(#106) |
| 식약처 공공데이터 | 약 정보의 근거. 이용허락 범위 제한이 없는 e약은요·의약품 허가정보만 씀 |

### D11. AWS 계정은 배포할 수 있을 때 만들고, 첫 배포는 수동

- 지금은 기능 개발에 집중하고 **배포할 만한 상태가 되면 팀장(김설아)이 만듭니다.** 그 전까지는 로컬 Docker Compose로 개발·확인합니다(12/18까지 로컬에서 끝내기).
- 첫 배포는 개발자 PC에서 `scripts/deployment.sh`로 amd64 이미지를 Docker Hub에 올리고 EC2에서 compose pull 하는 수동 방식입니다. 자동 배포(CD)는 계정을 만든 뒤 필요하면 검토합니다.
- PR마다 도는 CI(ruff 검사·포맷, pytest + pgvector)는 자동입니다.
- 리전은 시드니입니다. 서울로 옮기려면 고급 기능을 켜야 하는데, 켜면 조직이 생기면서 무료 크레딧 200달러가 사라져서 그대로 둡니다. 팀 시연은 테스트 데이터로 하고 처방전 원본은 확정 즉시, 미확정이어도 3시간 뒤 지웁니다(D4). 다만 시연 주소로 평가자 등 팀 밖 사람이 실제 카카오 계정으로 가입할 수 있어서, 가입 정보·건강 정보가 호주에 보관되는 것을 개인정보·민감정보 동의 [보기]의 처리 위탁·국외 이전(받는 곳 AWS, 호주 시드니)에 안내합니다. 실서비스라면 서울로 옮깁니다. (12/9 회의 안건 1, #234 리뷰)

## 5. 환경별 차이

| 항목 | 로컬 개발 | 배포 (EC2) |
| --- | --- | --- |
| 프론트 | `npm run dev` + 개발 서버 프록시(`/api` → `localhost:8000`) | nginx가 빌드 파일 서빙 |
| 파일 저장 | 로컬 폴더 | S3 |
| 설정 | `.env` (프로젝트 맨 위) | `envs/.prod.env` (LLM·OCR·카카오 키는 배포할 때 EC2에서) |
| AWS 계정 | 쓰지 않음 — 12/18까지 로컬에서 끝냄 | 배포할 만한 상태가 되면 팀장이 만듦 |

## 6. 아직 할 일·정할 것

| 항목 | 언제 | 누가 |
| --- | --- | --- |
| 메모리 측정 → AI 워커 분리·uvicorn 프로세스 수·t3.medium 유지 여부 (OCR 측정 끝, 가이드 생성 측정 남음 — `docs/memory_measurement.md`) | 12/9 | 전원 (가이드 생성 박유정, 3D 홈 메모리는 김설아) |
| DB 백업 방식 (예: `pg_dump` 주기 실행, EBS 스냅샷) | 12/2 멘토링 질문 후 | — |
| 리프레시 토큰 동시 재발급 유예 시간 | 12/2 멘토링 질문 후 | 최민정 |
| 건강 프로필 암호화 적용(공용 함수 `app/core/crypto.py`는 #104에서 만듦), 배포 서버에 `DATA_ENCRYPTION_KEY` 넣기 | 1차 | — |
| 가이드 생성 시간 초과(30초) → 실패 처리 | 1차 | 박유정 |
| `FileStore` 로컬·S3 구현, 정리 작업 10분 실행 | 1차 | 이재경·이채민 |
| 배포용 Claude 모델, Redis·시맨틱 캐시 필요 여부 (같은 입력 캐시는 DB로 만듦, D3) | 고도화 주간 | 박유정 |

## 7. 발표 예상 질문

| 질문 | 답의 근거 |
| --- | --- |
| 왜 MSA가 아니라 모놀리식인가요? | D1 |
| MVP에 AI 워커·Redis가 왜 필요한가요? / 왜 안 썼나요? | D3 (측정 결과로 결정) |
| 토큰은 어디에 저장하고, 탈취되면 어떻게 되나요? | D5 |
| 왜 Vercel이 아니라 nginx인가요? | D2 |
| LLM이 틀린 복약 정보를 만들면요? | D7 |
| 처방전 사진 같은 민감정보는 어떻게 다루나요? 외부로 나가나요? | D4, D8 |
| 서버 한 대인데 꺼지거나 DB가 날아가면요? 백업은요? | D1, 6장 |
| 배포하다 서버가 재시작되면 돌던 작업은요? | D3 |
| LLM API가 죽거나 요금이 폭주하면요? | D7 |
| OCR은 왜 CLOVA, 임베딩은 왜 OpenAI인가요? | D10 |
| 서버 사양은 왜 그걸로 했나요? | D1 |
| 비밀키는 어떻게 관리하나요? 자동 배포는요? | D5, D11 |
| 서버는 왜 서울이 아니라 시드니에 있나요? | D11 |

## 변경 이력

| 날짜 | 내용 |
| --- | --- |
| 2026-11-30 | 처음 작성 (11/27 회의 안건 1~3·6, 명세 3-1·4-1, 2주차 멘토링, 레포 코드 기준) |
| 2026-11-30 | 검수 반영: 개인정보 흐름(CLOVA·S3 원본) 명시, 암호화 '예정'으로 정정, 토큰 한계·로그인 CSRF, 사양·크레딧(운영진 가이드), D10 외부 서비스 선택 이유, D11 AWS 계정 시점·수동 배포, 6·7장 보강 |
| 2026-11-30 | 암호화 공용 함수(`app/core/crypto.py`, AES-256-GCM)와 키 `DATA_ENCRYPTION_KEY` 반영, `parsed_result`·`masked_lines` 암호화 적용(#104) |
| 2026-12-03 | D10 CLOVA 항목에 다른 OCR 비교 결과(CLOVA 유지) 반영(#68) |
| 2026-12-03 | D1·D3·6장에 OCR 처리 중 메모리 측정 결과와 제안(AI 워커 안 둠, uvicorn 3개, t3.medium 유지) 반영(#66). 결정은 12/9 |
| 2026-12-07 | D4·6장에 S3 EC2 IAM 역할 접근 방식 확정 및 prod compose·배포 스크립트·nginx 업로드 제한(30MB) 반영 |
| 2026-12-09 | D8에 사진 EXIF 지우기 결정(세운 뒤 다시 저장, ICC 유지, 해시는 원본 기준) 반영(#201) |
| 2026-12-10 | D11에 시드니 리전을 쓰는 이유, 7장에 예상 질문 한 줄 추가 (12/9 회의 안건 1) |
| 2026-12-10 | D11에 팀 밖 가입자 정보의 호주 보관을 국외 이전으로 안내한다는 내용 추가 (#234 리뷰) |
| 2026-12-10 | D2에 프론트 배포 방식(`frontend/Dockerfile` nginx 이미지, 없는 주소 → `index.html`, SSE 대기 시간 300초) 추가, 6장에서 해당 할 일 삭제 |
| 2026-12-11 | D9에 1·2차 ERD(`daol_erd_phase2.dbml`)를 함께 관리하는 ERD로 추가 |
| 2026-12-11 | D3·6장에 NFR-013 가이드 캐시를 Redis 없이 `guides.input_hash`로 만든 결정과 키 구성 반영 |
| 2026-12-11 | D8에 `document_pages.ocr_text`는 저장하지 않고 평문만 막는다는 내용 추가 (#125) |
| 2026-12-11 | 정리 작업·인증 표에 만료·무효화된 지 30일 지난 `refresh_tokens` 행 정리 추가 (#51) |
