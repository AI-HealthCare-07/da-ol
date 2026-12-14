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

```bash
cp envs/example.local.env .env              # 로컬용(앱과 docker compose가 읽는 파일)
cp envs/example.prod.env envs/.prod.env     # 배포용
```

> ⚠️ `.env` 파일에는 비밀번호·API 키가 들어가므로 절대 커밋하지 마세요.

Claude 호출(`app/core/llm/`)은 `ANTHROPIC_API_KEY`가 필요하고, 아래 값은 필요할 때만 바꿉니다(기본값은 `app/core/config.py`).

| 이름 | 기본값 | 뜻 |
| --- | --- | --- |
| `LLM_MODEL` | `claude-haiku-5-5` | 호출 모델(개발용) |
| `LLM_TIMEOUT_SEC` | `25.0` | 호출 한 번의 제한 시간(초) |
| `LLM_SDK_MAX_RETRIES` | `1` | SDK 자동 재시도 횟수(429·5xx·연결 오류) |
| `LLM_MAX_CONCURRENCY` | `4` | 앱 전체 동시 호출 수 |

DB를 처음 띄웠거나 프롬프트 파일(`app/core/llm/prompts/`)이 추가되면 프롬프트를 등록합니다. 등록되지 않은 프롬프트로는 LLM을 부르지 않습니다.

```bash
uv run python scripts/llm/register_prompts.py
```

처방 인식 프롬프트(`parse_document_v1`)를 바꿨다면 테스트 처방(가상 데이터)의 실제 Claude 응답을 다시 받아 둡니다. CI는 이 저장 응답만 씁니다(`app/tests/scan/fixtures/claude/README.md`).

```bash
uv run python scripts/llm/record_structurer.py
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
uv run uvicorn app.main:app --reload

# 워커 + Redis (가이드 생성은 워커가 함. 안 띄우면 가이드가 30초 뒤 실패로 보임, ARCHITECTURE D3)
# arq가 Windows에 없는 신호를 써서 워커는 Docker로 띄웁니다. 앱 코드를 바꾸면 docker compose restart worker
docker compose up -d redis worker

# (템플릿) AI Worker
uv run python -m ai_worker.main

# 정리 작업 (10분마다 3시간 지난 처방전 원본 삭제. compose에서는 cleanup 서비스)
uv run python -m app.jobs.cleanup          # 한 번만 돌리려면 --once
```

### 6. 서버 배포 (AWS EC2)

배포는 맥에서 `scripts/deployment.sh`로 합니다(이미지 빌드·푸시 → 서버에 설정 복사 → `docker compose up` → 마이그레이션·프롬프트 등록).
평소 배포는 https 질문에 **2**, 도메인 **daol.site**를 넣습니다. 1을 고르면 http 설정으로 덮어써집니다.

#### 새 서버에 처음 배포할 때 (https 인증서 발급)

`deployment.sh`는 인증서가 이미 있다고 보고 https 설정을 올립니다. 새 서버에서는 아래 순서로 인증서를 먼저 만듭니다(12/9 첫 배포 때 한 방법).

**사전 조건**: 도메인 A 레코드가 EC2 탄력적 IP(Elastic IP)를 가리키고, 보안 그룹에서 80·443이 열려 있어야 합니다 (Let's Encrypt가 80번으로 도메인을 확인). 서버에는 Docker가 설치돼 있어야 합니다.

1. 서버에 폴더 만들기 (스크립트가 `~/project/nginx/`로 설정을 복사함)
   ```bash
   mkdir -p ~/project/nginx
   ```
2. 맥에서 http로 먼저 배포: `./scripts/deployment.sh` → https 질문에 **1**
3. 서버에서 인증서 발급 (nginx가 80번에서 `/.well-known/acme-challenge/`를 내려 줌)
   ```bash
   cd ~/project
   docker compose run --rm --entrypoint certbot certbot certonly \
     --webroot -w /var/www/certbot -d daol.site \
     --email <이메일> --agree-tos --no-eff-email
   ```
4. `prod_https.conf`가 쓰는 두 파일 만들기 (webroot 방식은 이 두 파일을 만들지 않음)
   ```bash
   cat > options-ssl-nginx.conf <<'EOF'
   ssl_session_cache shared:le_nginx_SSL:10m;
   ssl_session_timeout 1440m;
   ssl_session_tickets off;
   ssl_protocols TLSv1.2 TLSv1.3;
   ssl_prefer_server_ciphers off;
   ssl_ciphers "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:DHE-RSA-AES128-GCM-SHA256:DHE-RSA-AES256-GCM-SHA384";
   EOF
   openssl dhparam -out ssl-dhparams.pem 2048
   docker compose cp options-ssl-nginx.conf nginx:/etc/letsencrypt/options-ssl-nginx.conf
   docker compose cp ssl-dhparams.pem nginx:/etc/letsencrypt/ssl-dhparams.pem
   ```
5. 맥에서 https로 다시 배포: `./scripts/deployment.sh` → https 질문에 **2**, 도메인 **daol.site** (스크립트가 `prod_https.conf`를 올리고 nginx를 reload함)
6. 확인: `https://daol.site/api/docs`가 열리고, 서버에서 `docker compose ps`를 했을 때 `auto-certbot`이 Up인지 봅니다(48시간마다 갱신 검사).

> `scripts/certbot.sh`는 템플릿에서 온 스크립트입니다. 두 파일을 받는 주소가 바뀌어서 지금은 그대로 쓰면 실패하니, 위 순서를 따르세요.

---

## 🧪 테스트 및 코드 품질

커밋·푸시할 때 훅(`.pre-commit-config.yaml`)이 아래 검사를 자동으로 돌리고, 통과하지 못하면 커밋·푸시가 막힙니다. CI(`.github/workflows/checks.yml`)도 PR마다 같은 검사를 합니다.

| 언제 | 검사 |
| --- | --- |
| 커밋 | Ruff 검사·포맷, `frontend/`가 바뀌면 `tsc` + ESLint |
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
- [요구사항 정의서](https://docs.google.com/spreadsheets/d/1RsXfK6RuYae77XL6NZB8Tsw4YlFMPLMS1o09t6q2Pi8/edit?gid=1563218030#gid=1563218030)
- [API 명세서](docs/planning/daol_API_명세서.md)
