<div align="center">

<img src="docs/assets/logo.png" width="820" alt="다올: 진료 기록 한 장으로, 복약부터 생활 습관까지 다 올바르게" />

# 다올 (Da-Ol)

**처방전 사진 한 장을 오늘의 약통으로 바꿔 드려요**

여러 병원의 약을 하나의 시간표로 모으고, 처방에 맞는 복약·생활습관 가이드를 만드는 AI 웹 서비스

[**🌱 다올 열어 보기**](https://daol.site)

<sub>오즈코딩스쿨 AI 헬스케어 7기 Final Project · 2026.11.16 ~ 12.30</sub>

</div>

## 어디부터 볼까요?

| 시간이 이만큼 있다면 | 이걸 보세요 |
| --- | --- |
| **1분** | [다올 직접 체험](https://daol.site)에서 **로그인 없이 둘러보기**를 선택하면 예시 처방과 가이드를 볼 수 있습니다. 체험 계정은 24시간 뒤 삭제됩니다. |
| **5분** | [발표 자료(HTML 다운로드)](docs/submission/결과보고서_발표자료_7기_3팀%28김설아,%20박유정,%20이재경,%20이채민,%20최민정%29.html) · [발표용 시연 영상](docs/submission/결과보고서_발표자료_시연영상_7기_3팀%28김설아,%20박유정,%20이재경,%20이채민,%20최민정%29.mp4) |
| **10분** | [프로젝트 결과보고서(PDF)](docs/submission/결과보고서_7기_3팀%28김설아,%20박유정,%20이재경,%20이채민,%20최민정%29.pdf) · [PPTX 원본](docs/submission/결과보고서_7기_3팀%28김설아,%20박유정,%20이재경,%20이채민,%20최민정%29.pptx) · [전체 기능 시연 영상](docs/submission/결과보고서_전체기능_시연영상_7기_3팀%28김설아,%20박유정,%20이재경,%20이채민,%20최민정%29.mp4) |
| **꼼꼼히** | [설계 결정과 이유](ARCHITECTURE.md) · [트러블슈팅 기록](docs/troubleshooting.md) · [제출 파일 모음](docs/submission/) |

발표 자료는 HTML 파일을 내려받아 Chrome에서 열어 주세요.

> 다올의 안내는 참고용이며 의사·약사의 진료와 복약지도를 대신하지 않습니다.

## 약봉투가 늘어날수록 어려워지는 것

내과에서 받은 약, 정형외과에서 받은 약. 처방은 병원마다 따로 나오지만 약을 먹는 하루는 하나입니다.
"1일 3회 식후 30분"을 내 일과의 몇 시로 바꾸는 일도, 약에 대한 궁금증을 푸는 일도 환자의 몫으로 남습니다.

다올은 **여러 병원을 다녀서 약 정리가 어려운 분**을 위해 만들었습니다. 고혈압·당뇨·이상지질혈증처럼 약을 오래 드시는 중장년·고령 환자를 기준으로 설계했습니다.

## 처방전 한 장이 꽃 한 송이가 되기까지

| ① 찍기 | ② 챙기기 | ③ 이해하기 | ④ 물어보기 | ⑤ 꽃 피우기 |
| :---: | :---: | :---: | :---: | :---: |
| <img src="docs/assets/readme/1_register.jpg" width="160" alt="처방전이나 약봉투를 촬영하는 처방 등록 화면"> | <img src="docs/assets/readme/2_home.jpg" width="160" alt="원형 약통과 오늘 먹을 약이 보이는 홈 화면"> | <img src="docs/assets/readme/3_guide.jpg" width="160" alt="먹는 법과 주의할 점이 보이는 복약 가이드 화면"> | <img src="docs/assets/readme/4_chat.jpg" width="160" alt="약에 대해 묻고 답하는 AI 건강 상담 화면"> | <img src="docs/assets/readme/5_garden.jpg" width="160" alt="약을 다 먹은 날마다 꽃이 핀 내 화단 화면"> |

<p align="center"><sub>가상 데이터로 띄운 화면입니다</sub></p>

1. **찍기**: 처방전이나 약봉투를 올리면 약 이름·용량·횟수·복용 조건을 읽습니다. 회원이 확인하고 저장하기 전에는 처방으로 등록하지 않습니다.
2. **챙기기**: 여러 처방을 내 식사·취침 시각에 맞춰 원형 약통 하나에 모읍니다. 복용 시각에 웹 푸시로 알리고, 30분이 지나도 체크가 없으면 파트너에게 카카오톡으로 알릴 수 있습니다.
3. **이해하기**: 식약처 공공데이터를 근거로 복약 가이드를, 건강 프로필까지 반영해 생활습관 가이드를 만듭니다.
4. **물어보기**: 챗봇이 지금 먹는 약을 알고 답합니다. 의사·약사에게 물어볼 질문은 진료 준비 목록에 담아 둡니다.
5. **꽃 피우기**: 하루 약을 다 먹으면 꽃이 피고 화단이 채워집니다. 놓친 날에도 꽃이 시들지 않습니다.

## 약을 다루는 서비스라서

| 걱정 | 다올이 하는 일 |
| --- | --- |
| AI가 약 먹는 시간을 틀리면? | 복용 시각은 AI가 아니라 **규칙으로 계산**합니다. 처방과 일과가 같으면 결과도 항상 같습니다 |
| AI가 잘못된 복약 정보를 알려 주면? | **가이드**는 처방에 없는 약, 처방과 다른 용량·횟수, 복용 중단·용량 변경 권유를 검사합니다. 문제가 있는 문장은 공공데이터 원문이나 확인 안내로 바꾸거나 뺍니다.<br/>**챗봇**은 답변이 끝난 뒤 전체 내용을 검사합니다. 문제가 있으면 답변은 그대로 두고 아래에 정정 안내를 덧붙입니다 |
| 위급한 질문이 들어오면? | AI를 부르기 전에 119·109 안내를 먼저 보여 줍니다. 하루 질문 한도를 다 써도 막지 않습니다 |
| 처방전 속 개인정보는? | 글자를 읽은 뒤 이름·주민등록번호·연락처 등을 가리고 AI에 보냅니다. 원본 사진은 저장을 확정하면 바로, 확정하지 않아도 3시간이 지나면 지웁니다 |

글자를 읽는 단계에서는 원본 이미지가 CLOVA OCR로 전송됩니다. 개인정보가 어디로 가는지는 [ARCHITECTURE D8](ARCHITECTURE.md)에 단계별로 적었습니다.

## 직접 재 본 결과

| 무엇을 | 결과 | 조건과 한계 |
| --- | --- | --- |
| [처방 인식](docs/ocr_field_accuracy.md) | 약 이름·용량·횟수·일수 각각 **31/31** | 가상 처방 이미지 13건. 비스듬히 찍은 사진에서는 크게 떨어짐 |
| [가이드 검증](docs/verify_performance.md) | 일부러 넣은 오류 1,434개 중 **1,401개(97.7%)** 검출 | 12/15 측정, 검증 규칙 v5 |
| [가이드 일관성](docs/consistency.md) | 가상 처방 6건 중 **5건**이 기준 충족 (반복 생성의 80% 이상이 같은 구조) | 처방마다 5~10번 생성. 문장까지 같지는 않음 |
| [챗봇 근거 검색](docs/meetings/2026-12-24_회의록.md) | 상위 5개 안에 정답이 든 질문 **13개 → 15개** (18개 중) | 임베딩 검색에 키워드 검색을 더한 효과. 검색 설정에 쓴 질문으로 측정 |
| [동시 처리](docs/memory_measurement.md) | 처방 20건을 동시에 등록해 가이드 **40개 모두 완성** | 운영 서버(t3.medium), 12/21. 가장 오래 걸린 가이드는 175초 |

## 재 보고 바꾼 결정

- **비싼 모델 대신 작은 모델을 더 깊게.** 복약 가이드는 Haiku의 effort를 high로 올리니 Sonnet low와 똑같이 18번 중 15번 쓸 수 있는 결과가 나왔고, 호출 비용은 약 1/7.7이었습니다. 느려진 만큼 약을 2개씩 나눠 동시에 부르고 기다리는 화면을 넣었습니다. ([비교 기록](docs/guide_model_comparison.md))
- **서버를 줄여 봤다가 되돌리기.** t3.small에 챗봇 질문 100개를 동시에 보내니 남은 메모리가 212 MiB까지 떨어져 t3.medium으로 되돌렸습니다. 발표 기간에는 t3.large로 운영합니다. ([측정 기록](docs/memory_measurement.md))
- **좋아 보여도 아직 넣지 않기.** 검색 결과를 다시 정렬하니 1위 정답이 21개 질문 중 8개에서 18개로 늘었습니다. 답변 품질을 아직 재지 않았고 회원 질문을 새 외부 업체에 보내야 해서 다음 과제로 남겼습니다. ([실험 기록](docs/rag_rerank_comparison.md))

## 어떻게 움직이나요?

```mermaid
flowchart LR
    U["브라우저 · 홈 화면 앱(PWA)"] -->|HTTPS| N["Nginx<br/>화면 파일 · API 프록시"]
    N --> API["FastAPI"]
    API -->|오래 걸리는 일| Q[("Redis 큐")]
    Q --> W["arq 워커<br/>처방 읽기 · 가이드 생성 · 알림"]
    API --> DB[("PostgreSQL<br/>+ pgvector")]
    W --> DB
    API --> S3[("S3<br/>처방전 원본 임시 보관")]
    W --> S3
    W --> OCR["CLOVA OCR"]
    W --> LLM["Claude"]
    API -->|챗봇 스트리밍| LLM
    API -->|챗봇 근거 검색| EMB["OpenAI 임베딩"]
    W -->|복약 가이드 원문 대조| EMB
```

처방 읽기와 가이드 생성은 큐에 넣고 워커가 처리해서, 그동안에도 API가 다른 요청을 받습니다. AWS EC2 한 대에서 Docker Compose로 운영합니다.

| 구분 | 기술 |
| --- | --- |
| Frontend | React 19, Vite, TypeScript, Tailwind CSS v4, React Router, three.js |
| Backend | Python 3.13, FastAPI, Tortoise ORM, Pydantic, arq |
| AI | Claude Haiku 5.5, CLOVA OCR, OpenAI `text-embedding-3-small`, Kiwi + BM25 |
| Data | PostgreSQL 16 (pgvector), Redis, 식약처 의약품 공공데이터, 정부 건강 자료 (공공누리 제1유형) |
| Infra | AWS EC2·S3, Docker Compose, Nginx, Certbot |
| 품질·협업 | pytest, Ruff, ESLint, pre-commit, GitHub Actions, Discord, Notion |

각 기술을 고른 이유와 고르지 않은 대안은 [ARCHITECTURE.md](ARCHITECTURE.md)의 결정 기록에 있습니다.

## 아직 하지 못한 것

- 함께 먹으면 안 되는 약 확인(DUR), 알약 사진 분류, 가이드 음성 듣기는 구현하지 않았습니다.
- 파트너 카카오톡 알림은 카카오 심사 전이라 앱에 등록된 팀원끼리만 받을 수 있습니다.
- 서버가 한 대라 EC2가 멈추면 서비스 전체가 멈춥니다.

## 만든 사람들

| 이름 | 맡은 일 |
| --- | --- |
| [김설아](https://github.com/seol-ditto) (팀장) | 프론트엔드, 알림, 포인트·꽃 상점, 둘러보기, CI·레포 관리 |
| [최민정](https://github.com/MJNSunny) | 인증, 처방·복용 기록, 맞춤 시간표, 워커·큐, 서버 측정과 배포 |
| [박유정](https://github.com/RJ-Park) | 약 데이터, 가이드 생성, 근거 검색(RAG), 챗봇 |
| [이재경](https://github.com/worud01253-creator) | 내 정보·탈퇴, 내 화단·연속 기록, 진료 준비 |
| [이채민](https://github.com/lcm9903) | 처방 인식(OCR), 가이드 검증 규칙, 인식·검증 성능 측정 |

12월 28일까지 PR 331개를 올리고 리뷰 726건을 주고받았습니다. 그 과정에서 겪은 문제는 [트러블슈팅 기록](docs/troubleshooting.md)에 모았습니다.

## 문서

- [**제출 파일 모음**](docs/submission/) · 결과보고서(PDF·PPTX), 발표 자료(HTML), 시연 영상 2편, 요구사항 정의서, API 명세서, ERD, 와이어프레임
- **기획**: [PRD](PRD.md) · [요구사항 정의서](docs/planning/requirements.md) · [사용자 시나리오](docs/planning/user-scenarios.md) · [와이어프레임](docs/planning/daol_wireframe.md)
- **설계**: [아키텍처와 결정 기록](ARCHITECTURE.md) · [API 명세서](docs/planning/daol_API_명세서.md) · [ERD](docs/planning/daol_erd.dbml) · [디자인 시스템](docs/design-system.md)
- **검증**: [테스트 시나리오](docs/test-scenarios.md) · [공용 테스트 처방 13건](docs/test-prescriptions/README.md) · [OCR 서비스 비교](docs/ocr_service_comparison.md)
- **협업**: [팀 규칙](docs/team_rules.md) · [회의록](docs/meetings/) · [멘토링 정리](docs/mentoring/) · [배포 가이드](docs/deploy.md)

---

# 개발자 안내

> 🤖 **AI 코딩 도구(Claude Code, Codex, Cursor 등)를 쓰기 전에 [`AGENTS.md`](AGENTS.md)를 먼저 읽어 주세요.**
> 작업 순서(분석 → 설계 → 개발 → 테스트), 함께 고칠 문서, 절대 하지 않는 것(의료 안전·보안)이 정리되어 있고, AI 도구도 같은 규칙을 읽고 작업합니다.

<details>
<summary><b>📂 디렉터리 구조</b></summary>

```text
.
├── ai_worker/          # 과정 템플릿 폴더 (쓰지 않음. 실제 워커는 app/worker.py)
├── app/                # FastAPI 서버 코드
│   ├── apis/           # API 라우터 (v1 버전 관리)
│   ├── core/           # 서버 설정 (pydantic-settings), DB 설정, JWT, Validator 등 핵심 기능
│   ├── dtos/           # 데이터 전송 객체 (Pydantic models)
│   ├── models/         # DB 테이블 정의
│   ├── dependencies/   # FastAPI 의존성 (로그인 회원 꺼내기 등)
│   ├── repositories/   # DB 조회 코드
│   ├── services/       # 비즈니스 로직
│   ├── jobs/           # 정리·알림 작업, 데모 원본 회원 만들기
│   ├── tests/          # 테스트. 기능별 폴더(auth, scan, drug 등)
│   ├── worker.py       # arq 워커 (처방 읽기, 가이드 생성, 알림 발송)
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

</details>

<details>
<summary><b>🚀 실행 방법 (설치 · 환경 변수 · 서버 실행 · 배포)</b></summary>

### 1. 사전 준비

- **Python** 3.13 이상
- **Node.js** 22(CI 기준)와 **npm**
- **uv** ([설치 가이드](https://github.com/astral-sh/uv))
- **Docker & Docker Compose**

### 2. 레포지토리 clone

```bash
git clone https://github.com/AI-HealthCare-07/da-ol.git ~/PycharmProjects/da-ol
cd ~/PycharmProjects/da-ol
```

### 3. 의존성 설치

저장소 루트에서 아래 명령을 한 줄씩 실행합니다. `app` 그룹과 기본 개발 도구만으로 API와 워커를 실행하고 백엔드 테스트를 돌릴 수 있습니다.

```bash
uv sync --group app --frozen
npm --prefix frontend ci
uv run pre-commit install
```

첫 명령이 가상환경 `.venv`를 만듭니다. PyCharm을 쓴다면 `Settings → Project → Python Interpreter`에서 이 환경을 선택합니다. 마지막 명령은 커밋·푸시 검사 훅을 설치하므로 클론마다 한 번 실행합니다.

### 4. 환경 변수와 DB 준비

`envs/`의 예시 파일을 복사해서 `.env` 파일을 만든 뒤, 내용을 상황에 맞게 수정합니다.

> 아래 명령은 `.env` 파일을 만들어서 AI 도구는 실행하지 못하게 막혀 있어요. 터미널에서 직접 실행해 주세요.
> 회원탈퇴(REQ-USER-011) 기능을 쓰려면 `.env`에 `KAKAO_ADMIN_KEY`도 채워 주세요(모든 회원 연결 해제가 가능하므로 외부 노출 주의).

```bash
cp envs/example.local.env .env              # 로컬용(앱과 docker compose가 읽는 파일)
cp frontend/.env.example frontend/.env.local  # 로컬 프론트용
cp envs/example.prod.env envs/.prod.env     # 배포할 때만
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

**DB 초기화와 프롬프트 등록**

처음 실행할 때는 DB가 준비된 뒤 마이그레이션을 적용하고 프롬프트를 등록합니다. 이후에는 새 마이그레이션이 생기면 `aerich upgrade`를, 프롬프트 파일(`app/core/llm/prompts/`)이 추가되면 등록 명령을 다시 실행합니다.

```bash
docker compose up -d --wait db
uv run aerich upgrade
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

**Docker Compose로 백엔드 실행** (API, 워커, 정리 작업, DB, Redis, Nginx)

```bash
docker compose up -d --build
```

실행 후 [http://localhost/api/docs](http://localhost/api/docs)에서 Swagger UI를 확인할 수 있습니다.

**프론트 실행**

저장소 루트에서 별도 터미널을 열고 아래 명령을 실행한 뒤 [http://localhost:5173](http://localhost:5173)에 접속합니다.

```bash
npm --prefix frontend run dev
```

`frontend/.env.local`에서 `VITE_USE_MOCK=false`로 설정하면 로컬 API에 연결합니다. 예시 파일의 기본값인 `true`로 두면 로그인 없이 가짜 데이터로 화면을 볼 수 있습니다. 자세한 설정은 [프론트 실행 안내](frontend/README.md)를 참고하세요.

**백엔드 개별 실행** (개발용)

```bash
# FastAPI 서버
uv run uvicorn app.main:app --reload --no-access-log

# 워커 + Redis (처방 읽기·가이드 생성은 워커가 함. 안 띄우면 처방 읽기는 90초, 가이드는 5분 뒤 실패로 보임, ARCHITECTURE D3)
# 처방 읽기는 워커가 fastapi가 저장한 원본을 같은 볼륨(upload_volume)에서 읽어요. uvicorn을 호스트에서 띄우면 ./uploads에
# 저장돼 워커가 못 찾고 ocr_failed(ocr_error)가 되니, 처방 등록을 시험할 땐 fastapi도 컨테이너로 띄워 주세요:
#   docker compose up -d fastapi redis worker
# arq가 Windows에 없는 신호를 써서 워커는 Docker로 띄웁니다. 앱 코드를 바꾸면 docker compose restart worker
docker compose up -d redis worker

# 정리 작업 (10분마다 3시간 지난 처방전 원본 삭제. compose에서는 cleanup 서비스)
uv run python -m app.jobs.cleanup          # 한 번만 돌리려면 --once
```

**데모에 필요한 의약품 공공데이터 적재**

**1. JSONL 파일 준비**

공공데이터포털 인증키로 [e약은요](scripts/drugs/fetch_easy_drug_all.py), [허가 목록](scripts/drugs/fetch_permit_all.py), [허가 상세정보](scripts/drugs/fetch_permit_detail_all.py)를 같은 날에 받습니다. [변환 스크립트](scripts/drugs/build_drug_rows.py)의 `FETCHED`를 수집일(`YYYYMMDD`)과 맞추고 `uv run python -m scripts.drugs.build_drug_rows`를 실행하면 `~/Documents/final_project/data/processed/`에 JSONL 파일이 생깁니다. 이미 파일이 있다면 아래 명령의 예시 경로를 실제 파일 경로로 바꿔 사용합니다.

**2. 기존 DB를 갱신할 때만 먹는 약 여부 확인**

DB를 켠 상태에서 [비교 스크립트](scripts/drugs/check_non_oral_words.py)로 새 파일과 현재 DB의 `is_oral` 값을 품목기준코드별로 비교합니다. 분류가 바뀌어도 명령은 정상 종료하므로, 출력된 변경 건수와 약 이름 예시를 확인한 뒤 적재합니다.

```bash
uv run python -m scripts.drugs.check_non_oral_words --rows ~/Documents/final_project/data/processed/drugs_rows_20261124.jsonl
```

**3. DB에 적재**

[적재 스크립트](scripts/drugs/load_drugs.py)에 준비한 JSONL 파일을 전달합니다. 같은 품목기준코드가 이미 있으면 해당 약 정보를 갱신합니다.

```bash
uv run python -m scripts.drugs.load_drugs ~/Documents/final_project/data/processed/drugs_rows_20261124.jsonl
```

**데모 원본 회원 만들기** (로그인 화면 [로그인 없이 둘러보기]용, REQ-USER-014, ARCHITECTURE D12)

둘러보기는 원본 회원(`kakao_id=demo_template`)의 처방 2건(공용 테스트 처방 Case 07·05)과 가이드를 복사해 데모 회원을 만듭니다. DB에 원본 회원이 없으면 둘러보기가 503이 되니, DB·공공데이터(`drugs`)·프롬프트 등록을 마치고 **워커와 Redis를 켠 뒤** 한 번 실행합니다.

```bash
uv run python -m app.jobs.demo_template            # 이미 있으면 가이드 상태만 확인하고 끝남
# 원본 회원을 지우고 다시 만들 때만 실행
# uv run python -m app.jobs.demo_template --reset
# 배포 서버: docker compose exec -T fastapi uv run --no-sync python -m app.jobs.demo_template
```

- 로컬에서 둘러보기를 켜려면 루트 `.env`에 `DEMO_ENABLED=true`를, `frontend/.env.local`에 `VITE_DEMO_ENABLED=true`와 `VITE_USE_MOCK=false`를 설정한 뒤 백엔드와 프론트를 다시 실행합니다. 백엔드 설정이 꺼져 있으면 `POST /api/v1/auth/demo`가 404를 반환하고, 프론트 설정이 꺼져 있으면 로그인 화면에 버튼이 보이지 않습니다.
- 원본 회원 생성 명령은 가이드 4개가 모두 완성될 때까지 최대 10분 기다립니다. 개별 가이드가 5분 제한을 넘기거나 생성에 실패하면 그 전에 종료합니다. 워커 로그를 확인한 뒤 `--reset`으로 원본 회원을 다시 만듭니다.
- 워커가 계속 재시작하면 `docker compose up -d --build worker`로 이미지를 다시 빌드합니다.
- 약 7개 중 하나라도 공공데이터에서 찾지 못하면 아무것도 만들지 않고 못 찾은 약 이름을 알려 줍니다(시드의 `SEED_…` 약은 쓰지 않음).
- 가이드 프롬프트나 모델을 바꾼 뒤에도 `--reset`으로 다시 만들어야 둘러보기에 새 가이드가 보입니다. 다른 회원·`drugs`·이미 만든 데모 회원은 그대로입니다.

### 6. 서버 배포 (AWS EC2)

배포는 맥에서 `scripts/deployment.sh`로 합니다. 처음 서버 세팅, 새 서버 첫 HTTPS 인증서 발급, 평소 배포, 롤백, 배포 뒤 확인 순서는 [`docs/deploy.md`](docs/deploy.md)를 봅니다.
평소 배포는 https 질문에 **2**, 도메인 **daol.site**를 넣습니다. 1을 고르면 http 설정으로 덮어써집니다.

</details>

<details>
<summary><b>🧪 테스트 및 코드 품질</b></summary>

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

</details>

<details>
<summary><b>📝 개발 가이드</b></summary>

- **API 추가**: `app/apis/v1/` 아래에 라우터 파일을 만들고 `app/apis/v1/__init__.py`에 등록합니다.
- **DB 모델 추가**: `app/models/`에 Tortoise 모델을 정의하고 `app/core/db/databases.py`의 `TORTOISE_APP_MODELS` 리스트에 추가합니다.
- **AI 작업 추가**: `app/services/`에 처리 로직을 작성하고 `app/worker.py`의 `functions`에 등록한 뒤, API에서는 `app/core/queue.py`로 큐에 넣습니다.
- **테스트 추가**: `app/tests/기능이름/` 안에 둡니다. 같은 기능 테스트끼리 쓰는 가짜 객체는 그 폴더의 `fakes.py`에 둡니다(예: `app/tests/scan/fakes.py`).
- **기능 이름**: `auth`, `user`, `scan`(처방 사진 인식), `prescription`, `guide`, `chat`, `drug`, `notification`(알림). 백엔드 테스트 폴더 이름은 이 목록에 맞춥니다. 프론트 `pages` 슬라이스는 화면 단위로 나누고, 기능과 1:1로 맞는 화면에만 기능 이름을 씁니다. 공용 코드(`app/core/`, `app/models/fields.py` 등)의 테스트는 `app/tests/core/`에 둡니다.
- **개발용 인증 토큰 발급 (Swagger 테스트)**:
  ```text
  1. uv run python scripts/seed.py             # 시드 회원(김다올)·테스트 처방 적재
  2. uv run python scripts/issue_dev_token.py  # 액세스 토큰 출력 (30분 유효)
  3. Swagger(/api/docs) → Authorize에 붙여 넣기, 만료되면 2번 다시
  ```

</details>

<details>
<summary><b>🤝 협업 규칙</b></summary>

자세한 내용은 [팀 규칙](docs/team_rules.md)에 있습니다.

- 브랜치는 최신 `dev`에서 `feat/`·`fix/`·`docs/` 등으로 만들고, `main`·`dev`에는 직접 push하지 않습니다.
- 커밋 메시지는 `feat: 복약 안내 생성 API 추가`처럼 `태그: 설명` 형식으로 씁니다.
- PR은 `dev`로 올리고 최소 1명의 승인을 받은 뒤 머지합니다.

</details>
