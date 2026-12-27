<div align="center">

<!-- 로고 이미지가 준비되면 아래 경로에 넣어주세요 -->
<img src="docs/assets/logo.png" width="600" alt="다올 로고" />

# 다올 (Da-Ol)

**진료 기록 기반 복약 안내 및 생활 습관 개선 가이드 자동 생성 시스템**

*다(전부) + 올(올바른) — 올바른 복약 안내와 생활 습관 개선을 모두 아우르는 서비스*

</div>

---

> 🤖 **AI 코딩 도구(Claude Code, Codex, Cursor 등)를 쓰기 전에 [`AGENTS.md`](AGENTS.md)를 먼저 읽어 주세요.**
> 작업 순서(분석 → 설계 → 개발 → 테스트), 함께 고칠 문서, 절대 하지 않는 것(의료 안전·보안)이 정리되어 있고, AI 도구도 같은 규칙을 읽고 작업합니다.

## 📌 프로젝트 소개

진료 기록을 바탕으로 환자에게 꼭 필요한 **복약 안내**와 **생활 습관 개선 가이드**를 자동으로 만들어 주는 AI 웹 서비스입니다.

- **개발 기간**: 2026.11.16 ~ 2026.12.30
- **과정**: 오즈코딩스쿨 AI 헬스케어 부트캠프 Final Project

### 이런 문제를 해결하고 싶어요

> 하루에 챙겨야 할 약이 너무 많아요, 이 약들을 같이 복용해도 되는지, 언제 복용하는 게 가장 효과적인지 모르겠어요

### 주요 기능

| 기능 | 설명 |
| --- | --- |
| 진료 기록 입력 | (작성 예정) |
| 복약 안내 생성 | (작성 예정) |
| 생활 습관 개선 가이드 생성 | (작성 예정) |
| (추가 기능) | (작성 예정) |

---

## 🛠 기술 스택

| 구분 | 기술 |
| --- | --- |
| Frontend | React 19, Vite, TypeScript, Tailwind CSS v4, React Router |
| Backend | FastAPI, Tortoise ORM, Pydantic |
| AI / LLM | (작성 예정) |
| Database | PostgreSQL (pgvector), Redis |
| Infra / 배포 | Docker Compose, Nginx, AWS EC2 |
| 패키지 관리 | uv |
| 코드 품질 | Ruff, Pytest |
| 협업 도구 | GitHub, Discord, Notion |

---

## 🏗 시스템 구조

API 서버(FastAPI)와 AI 작업을 처리하는 워커(AI Worker)를 분리한 구조입니다. 복약 안내·생활 습관 가이드 생성처럼 시간이 걸리는 AI 작업은 워커가 맡고, API 서버는 요청 처리에 집중합니다.

> (작성 예정) 아키텍처 다이어그램, ERD

### 📂 디렉터리 구조

```text
.
├── ai_worker/          # AI 모델 추론 및 학습 관련 코드 (Worker)
│   ├── core/           # 워커 설정 및 로거
│   ├── models/         # AI 모델 파일 보관
│   ├── tasks/          # 실제 처리할 작업 정의
│   └── main.py         # 워커 진입점
├── app/                # FastAPI 서버 코드
│   ├── apis/           # API 라우터 (v1 버전 관리)
│   ├── core/           # 서버 설정 (pydantic-settings), DB 설정, JWT, Validator 등 핵심 기능
│   ├── dtos/           # 데이터 전송 객체 (Pydantic models)
│   ├── models/         # DB 테이블 정의
│   ├── dependencies/   # FastAPI 의존성 (로그인 회원 꺼내기 등)
│   ├── repositories/   # DB 조회 코드
│   ├── services/       # 비즈니스 로직
│   ├── tests/          # 테스트. 기능별 폴더(auth, scan, drugs 등)
│   └── main.py         # FastAPI 애플리케이션 진입점
├── docs/               # 회의록, 팀 규칙 등 문서
├── envs/               # 환경 변수 설정 파일 (.env)
├── frontend/           # React(Vite) 프론트엔드. 폴더 규칙은 frontend/README.md 참고
├── infra/              # 인프라 설정 관련 디렉터리
│   ├── docker/         # Docker Compose 설정 (운영용)
│   └── nginx/          # Nginx 설정 파일 (리버스 프록시)
├── scripts/            # 배포 및 CI용 쉘 스크립트
├── docker-compose.yml  # 로컬 개발용 서비스 실행 설정
└── pyproject.toml      # uv 기반 의존성 관리 설정
```

---

## 🚀 실행 방법

### 1. 사전 준비

- **Python** 3.13 이상
- **uv** ([설치 가이드](https://github.com/astral-sh/uv))
- **Docker & Docker Compose**

### 2. 레포지토리 clone

```bash
git clone https://github.com/AI-HealthCare-07/da-ol.git ~/PycharmProjects/da-ol
cd ~/PycharmProjects/da-ol
```

### 3. 의존성 설치

```bash
# 전체 의존성 설치 (가상환경 .venv 자동 생성). 테스트까지 돌리려면 이걸로 설치하세요
uv sync --all-groups

# 특정 그룹만 설치하려는 경우
uv sync --group app  # API 서버용 (httpx 등. 백엔드 테스트에 필요)
uv sync --group ai   # AI 워커용
```

설치 후 PyCharm에서 `Settings → Project → Python Interpreter`로 들어가 `.venv`를 인터프리터로 선택해주세요.

그다음 커밋·푸시 검사(훅)를 켭니다. 클론마다 한 번만 하면 되고, Windows PowerShell 5.1은 `&&`가 안 되니 한 줄씩 실행합니다.

```bash
uv sync --group app --frozen
npm --prefix frontend ci
uv run pre-commit install
```

### 4. 환경 변수 설정

`envs/`의 예시 파일을 복사해서 `.env` 파일을 만든 뒤, 내용을 상황에 맞게 수정합니다.

> 아래 명령은 `.env` 파일을 만들어서 AI 도구는 실행하지 못하게 막혀 있어요. 터미널에서 직접 실행해 주세요.
> 회원탈퇴(REQ-USER-011) 기능을 쓰려면 `.env`에 `KAKAO_ADMIN_KEY`도 채워 주세요(모든 회원 연결 해제가 가능하므로 외부 노출 주의).

```bash
cp envs/example.local.env .env              # 로컬용(앱과 docker compose가 읽는 파일)
cp envs/example.prod.env envs/.prod.env     # 배포용
```

> ⚠️ `.env` 파일에는 비밀번호·API 키가 들어가므로 절대 커밋하지 마세요.

Claude 호출(`app/core/llm/`)은 `ANTHROPIC_API_KEY`가 필요하고, 아래 값은 필요할 때만 바꿉니다(기본값은 `app/core/config.py`).

| 이름 | 기본값 | 뜻 |
| --- | --- | --- |
| `LLM_MODEL` | `claude-haiku-5-5` | 처방 인식·생활습관 가이드·챗봇 호출 모델 |
| `LLM_GUIDE_MEDICATION_MODEL` | `claude-haiku-5-5` | 복약 가이드 호출 모델 (effort high) |
| `LLM_TIMEOUT_SEC` | `25.0` | 호출 한 번의 제한 시간(초). 복약 가이드만 60초(`medication_guide.py`) |
| `LLM_SDK_MAX_RETRIES` | `1` | SDK 자동 재시도 횟수(429·5xx·연결 오류) |
| `LLM_MAX_CONCURRENCY` | `10` | 프로세스 하나의 동시 호출 수. 워커 1개와 챗봇을 부르는 API(uvicorn) 3개가 각각 이 값을 써서 서버 전체 최대 40건 |
| `OCR_MAX_CONCURRENCY` | `5` | 워커 하나의 CLOVA 동시 호출 수. 넘으면 CLOVA가 호출 제한(code=0025)으로 거절 |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI 임베딩 모델(`OPENAI_API_KEY` 필요, 1536차원 고정) |

웹 푸시 알림(REQ-NOTI-002)에는 VAPID 키 한 쌍이 필요합니다. 아래 명령이 출력한 줄을 서버는 `.env`·`envs/.prod.env`에, 공개키는 프론트(로컬 `frontend/.env.local`, 배포 `envs/.prod.env`의 `VITE_VAPID_PUBLIC_KEY`)에 넣습니다.
`VAPID_SUBJECT`는 `mailto:`로 시작하는, 메일을 받아 볼 수 있는 연락처로 바꿉니다. 비밀키는 커밋하지 않습니다. 키가 비어 있으면 워커가 푸시 보내기만 건너뜁니다.

- **로컬 개발**: 팀원이 각자 새로 만들어 씁니다. 키를 서로 공유할 필요가 없습니다.
- **운영**: 한 쌍을 정해 `envs/.prod.env`에만 두고, 비밀키는 배포 담당에게만 1:1로 전달합니다. 배포 중에는 바꾸지 않습니다(바꾸면 모두 알림을 다시 켜야 함).

```bash
uv run python scripts/generate_vapid_keys.py
```

DB를 처음 띄웠거나 프롬프트 파일(`app/core/llm/prompts/`)이 추가되면 프롬프트를 등록합니다. 등록되지 않은 프롬프트로는 LLM을 부르지 않습니다.

```bash
uv run python scripts/llm/register_prompts.py
```

처방 인식 프롬프트(`parse_document_v1`)를 바꿨다면 테스트 처방(가상 데이터)의 실제 Claude 응답을 다시 받아 둡니다. CI는 이 저장 응답만 씁니다(`app/tests/scan/fixtures/claude/README.md`).

```bash
uv run python scripts/llm/record_structurer.py
```

RAG 근거 자료(공공누리 제1유형, `scripts/rag/rag_sources.csv`)를 `rag_documents`·`rag_chunks`에 넣습니다. 1단계는 키 없이 본문을 받아 조각 파일을 만들고, 2단계는 `OPENAI_API_KEY`로 임베딩해 DB에 넣습니다. 파일 경로는 본인 컴퓨터 경로로 지정합니다. 자료 목록에서 문서를 제외한 뒤에는 DB의 `rag_documents`를 비우고 다시 넣습니다.

```bash
uv run python -m scripts.rag.build_rag_rows --out ../data/processed/rag_rows_20261210.jsonl
uv run python -m scripts.rag.load_rag ../data/processed/rag_rows_20261210.jsonl
```

이미 적재된 조각에는 키워드 검색용 낱말(`rag_chunks.search_text`)만 채웁니다. OpenAI를 호출하지 않으며, 비어 있는 조각만 채우므로 여러 번 실행해도 됩니다.

```bash
uv run python -m app.jobs.fill_search_text
```

### 5. 서버 실행

**Docker Compose로 전체 실행** (API, Worker, DB, Redis, Nginx)

```bash
docker compose up -d --build
```

실행 후 [http://localhost/api/docs](http://localhost/api/docs)에서 Swagger UI를 확인할 수 있습니다.

**개별 실행** (개발용)

```bash
# FastAPI 서버
uv run uvicorn app.main:app --reload --no-access-log

# 워커 + Redis (처방 읽기·가이드 생성은 워커가 함. 안 띄우면 처방 읽기는 90초, 가이드는 5분 뒤 실패로 보임, ARCHITECTURE D3)
# 처방 읽기는 워커가 fastapi가 저장한 원본을 같은 볼륨(upload_volume)에서 읽어요. uvicorn을 호스트에서 띄우면 ./uploads에
# 저장돼 워커가 못 찾고 ocr_failed(ocr_error)가 되니, 처방 등록을 시험할 땐 fastapi도 컨테이너로 띄워 주세요:
#   docker compose up -d fastapi redis worker
# arq가 Windows에 없는 신호를 써서 워커는 Docker로 띄웁니다. 앱 코드를 바꾸면 docker compose restart worker
docker compose up -d redis worker

# (템플릿) AI Worker
uv run python -m ai_worker.main

# 정리 작업 (10분마다 3시간 지난 처방전 원본 삭제. compose에서는 cleanup 서비스)
uv run python -m app.jobs.cleanup          # 한 번만 돌리려면 --once
```

**데모 원본 회원 만들기** (로그인 화면 [로그인 없이 둘러보기]용, REQ-USER-014, ARCHITECTURE D12)

둘러보기는 원본 회원(`kakao_id=demo_template`)의 처방 2건(공용 테스트 처방 Case 07·05)과 가이드를 복사해 데모 회원을 만듭니다. DB에 원본 회원이 없으면 둘러보기가 503이 되니, DB·공공데이터(`drugs`)·프롬프트 등록을 마치고 **워커와 Redis를 켠 뒤** 한 번 실행합니다.

```bash
uv run python -m app.jobs.demo_template            # 이미 있으면 가이드 상태만 확인하고 끝남
uv run python -m app.jobs.demo_template --reset    # 원본 회원만 지우고 다시 만듦
# 배포 서버: docker compose exec -T fastapi uv run --no-sync python -m app.jobs.demo_template
```

- 둘러보기는 `.env`에 `DEMO_ENABLED=true`일 때만 열립니다(기본 false, 꺼져 있으면 `POST /auth/demo`가 404).
- 가이드 4개가 다 만들어질 때까지 최대 3분 기다리고, 하나라도 실패하거나 시간이 넘으면 실패로 끝납니다. 이때는 워커 로그를 보고 `--reset`으로 다시 만듭니다.
- 먼저 가이드 프롬프트(지금 버전)가 등록됐는지 봅니다. 프롬프트 파일 버전이 바뀌었으면 `scripts/llm/register_prompts.py`를 먼저 돌립니다. 워커가 5분 안에 가이드를 못 만들면 바로 멈추는데, 워커가 계속 재시작하면 이미지가 오래된 것이니 `docker compose up -d --build worker`로 다시 띄웁니다(12/15 로컬에서 `arq`가 없는 옛 이미지).
- 약 7개 중 하나라도 공공데이터에서 찾지 못하면 아무것도 만들지 않고 못 찾은 약 이름을 알려 줍니다(시드의 `SEED_…` 약은 쓰지 않음).
- 가이드 프롬프트나 모델을 바꾼 뒤에도 `--reset`으로 다시 만들어야 둘러보기에 새 가이드가 보입니다. 다른 회원·`drugs`·이미 만든 데모 회원은 그대로입니다.

### 6. 서버 배포 (AWS EC2)

배포는 맥에서 `scripts/deployment.sh`로 합니다. 처음 서버 세팅, 새 서버 첫 HTTPS 인증서 발급, 평소 배포, 롤백, 배포 뒤 확인 순서는 [`docs/deploy.md`](docs/deploy.md)를 봅니다.
평소 배포는 https 질문에 **2**, 도메인 **daol.site**를 넣습니다. 1을 고르면 http 설정으로 덮어써집니다.

---

## 🧪 테스트 및 코드 품질

커밋·푸시할 때 훅(`.pre-commit-config.yaml`)이 아래 검사를 자동으로 돌리고, 통과하지 못하면 커밋·푸시가 막힙니다. CI(`.github/workflows/checks.yml`)도 PR마다 같은 검사를 합니다.

| 언제 | 검사 |
| --- | --- |
| 커밋 | `origin/dev`에 이미 있는 마이그레이션 파일을 고치거나 지웠는지, Ruff 검사·포맷, `frontend/`가 바뀌면 `tsc` + ESLint |
| 푸시 | 백엔드 pytest (`app/`, `ai_worker/`, `pyproject.toml`, `uv.lock`, `.py`가 바뀔 때만. DB 컨테이너 필요: `docker compose up -d db`. 전체 테스트라 1~2분 걸림) |

훅을 켜기 전에 만든 브랜치는 최신 `dev`를 먼저 받아 주세요. `.pre-commit-config.yaml`이 없는 브랜치에서는 커밋이 막힙니다.

직접 돌릴 때는 아래 스크립트를 씁니다.

```bash
./scripts/ci/run_test.sh          # 테스트 (Pytest)
./scripts/ci/code_formatting.sh   # 코드 포맷팅 (Ruff)
```

---

## 📝 개발 가이드

- **API 추가**: `app/apis/v1/` 아래에 라우터 파일을 만들고 `app/apis/v1/__init__.py`에 등록합니다.
- **DB 모델 추가**: `app/models/`에 Tortoise 모델을 정의하고 `app/core/db/databases.py`의 `TORTOISE_APP_MODELS` 리스트에 추가합니다.
- **AI 로직 추가**: `ai_worker/tasks/`에 처리 로직을 작성하고 `ai_worker/main.py`에서 호출하도록 구성합니다.
- **테스트 추가**: `app/tests/기능이름/` 안에 둡니다. 같은 기능 테스트끼리 쓰는 가짜 객체는 그 폴더의 `fakes.py`에 둡니다(예: `app/tests/scan/fakes.py`).
- **기능 이름**: `auth`, `user`, `scan`(처방 사진 인식), `prescription`, `guide`, `chat`, `drug`. 백엔드 테스트 폴더와 프론트 `pages` 슬라이스 이름을 이 목록에 맞춥니다. 기능에 속하지 않는 공용 코드(`app/core/`, `app/models/fields.py`같은 공용 칸) 테스트는 `app/tests/core/`에 둡니다.
- **개발용 인증 토큰 발급 (Swagger 테스트)**:
  ```text
  1. uv run python scripts/seed.py             # 시드 회원(김다올)·테스트 처방 적재
  2. uv run python scripts/issue_dev_token.py  # 액세스 토큰 출력 (30분 유효)
  3. Swagger(/api/docs) → Authorize에 붙여 넣기, 만료되면 2번 다시
---

## 🤝 협업 규칙

> 자세한 내용은 [팀 규칙](docs/team_rules.md)을 확인해주세요.

### 소통 채널

- **Discord**: 실시간 소통, PR·리뷰 요청 알림 (GitHub 웹훅 연동)
- **Notion**: 회의록, 요구사항 정의서 등 산출물 정리
- **GitHub**: 코드 관리, 이슈·PR

### 브랜치 전략 (초안)

```
main        배포용 (직접 push 금지)
└─ dev      개발 통합 브랜치
   └─ feat/기능명    기능 개발
   └─ fix/버그명     버그 수정
```

### 커밋 메시지 규칙 (초안)

| 태그 | 의미 |
| --- | --- |
| `feat` | 새로운 기능 추가 |
| `fix` | 버그 수정 |
| `docs` | 문서 수정 |
| `refactor` | 코드 리팩토링 |
| `style` | 코드 포맷팅 (동작 변화 없음) |
| `test` | 테스트 코드 |
| `chore` | 빌드, 설정 파일 등 기타 |

예시: `feat: 복약 안내 생성 API 추가`

### PR 규칙 (초안)

1. 작업 브랜치에서 `dev`로 PR을 올립니다.
2. 최소 1명 이상의 리뷰 승인 후 머지합니다.
3. PR이 올라오면 Discord로 알림이 가고, 재리뷰 요청 시 리뷰어가 멘션됩니다.

---

## 📚 문서

- [회의록](docs/meetings/)
- [팀 규칙](docs/team_rules.md)
- [배포 가이드](docs/deploy.md)
- [요구사항 정의서](https://docs.google.com/spreadsheets/d/1RsXfK6RuYae77XL6NZB8Tsw4YlFMPLMS1o09t6q2Pi8/edit?gid=1563218030#gid=1563218030)
- [API 명세서](docs/planning/daol_API_명세서.md)
