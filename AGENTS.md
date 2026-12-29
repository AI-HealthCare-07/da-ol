# AGENTS.md — 다올(Da-Ol) 작업 규칙

<!--
이 파일은 AI 코딩 도구(Claude Code, Codex, Cursor 등)가 이 레포에서 작업을 시작할 때 먼저 읽는 규칙입니다. 사람도 같은 규칙을 따릅니다.
자세한 내용은 링크로 가리키고, 이 파일에는 코드만 봐서는 알 수 없는 규칙만 둡니다(200줄 이하 유지).
Claude Code는 루트의 CLAUDE.md(@AGENTS.md)를 거쳐 이 파일을 읽습니다. 이 주석은 AI에게 전달되지 않습니다.
-->

## 1. 프로젝트 한 줄

처방전 사진을 읽어 복약 시간표를 만들고, 처방에 맞는 복약·생활습관 가이드와 챗봇을 제공하는 AI 웹 서비스입니다.
대표 타겟은 만성질환으로 여러 먹는 약을 오래 복용하는 중장년·고령 환자이고, 문제 정의는 **"여러 병원을 다녀서 약 정리가 어려운 분"**입니다(`requirements.md` 작성 기준).

## 2. 작업 전에 읽을 문서

| 알고 싶은 것 | 문서 |
| --- | --- |
| 폴더 구조·실행 방법·개발 가이드 (API·모델·테스트 추가 위치) | [`README.md`](README.md) |
| 무엇을, 누구를 위해, 어디까지 만드나 | [`PRD.md`](PRD.md) |
| 시스템 구조와 결정 이유 | [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| 요구사항 (`REQ-...` ID, 1차/2차/3차) | [`docs/planning/requirements.md`](docs/planning/requirements.md) |
| 화면 흐름·확인 포인트 | [`docs/planning/user-scenarios.md`](docs/planning/user-scenarios.md) |
| 화면 번호(A~F)와 구성 | [`docs/planning/daol_wireframe.md`](docs/planning/daol_wireframe.md) |
| API 모양·에러 코드·담당 | [`docs/planning/daol_API_명세서.md`](docs/planning/daol_API_명세서.md) |
| DB 테이블 (1차 구현 기준) | [`docs/planning/daol_erd_phase1.dbml`](docs/planning/daol_erd_phase1.dbml) |
| DB 테이블 (1·2차 구현 기준) | [`docs/planning/daol_erd_phase2.dbml`](docs/planning/daol_erd_phase2.dbml) |
| DB 테이블 (1·2·3차 전체) | [`docs/planning/daol_erd.dbml`](docs/planning/daol_erd.dbml) |
| 2차 기능 담당·2차 DB 변경 | [`docs/planning/daol_2차_담당.md`](docs/planning/daol_2차_담당.md) |
| 결정이 내려진 맥락 | [`docs/meetings/`](docs/meetings/), [`docs/mentoring/`](docs/mentoring/) |
| 팀 협업 규칙 (브랜치·커밋·PR·리뷰) | [`docs/team_rules.md`](docs/team_rules.md) |
| 코드 짜기 전에 읽을 컨벤션 (계층별 역할·로깅·스타일, 리뷰 기준도 같음) | [`docs/be-code-convention.md`](docs/be-code-convention.md), [`docs/fe-code-convention.md`](docs/fe-code-convention.md) |
| 겪었던 문제와 해결 방법 | [`docs/troubleshooting.md`](docs/troubleshooting.md) |
| 프론트 폴더 규칙 (FSD) | [`frontend/README.md`](frontend/README.md) |
| 공용 테스트 처방 13건 | [`docs/test-prescriptions/README.md`](docs/test-prescriptions/README.md) |

## 3. 작업 순서 (SDLC) — 가장 중요한 규칙

코드를 짜기 전에 **분석 → 설계 → 개발 → 테스트** 순서를 지키고, 단계마다 문서를 남깁니다.

1. **분석**: 이 작업이 어떤 요구사항(`REQ-...`)과 시나리오 단계에 해당하는지 먼저 찾습니다. PRD 범위(1차/2차/3차) 밖이면 만들지 말고 사람에게 물어봅니다.
2. **설계**: API 명세서·ERD에서 정해진 모양을 확인합니다. 모양을 바꿔야 하면 코드보다 **문서를 먼저** 고치고, 그 섹션 담당자에게 확인받습니다(명세서 0장 규칙).
3. **개발**: 아래 4·5장의 규칙을 지킵니다. 작은 단위로 커밋합니다.
4. **테스트**: 기능 폴더(`app/tests/기능이름/`)에 pytest를 추가하고, PR 전에 6장의 확인 명령을 모두 통과시킵니다.

### AI가 코드를 고치는 순서

한 번에 많이 고치지 않도록 **계획 → 한 항목씩 → 검증** 순서로 일합니다.

1. **계획 먼저**: 파일을 고치기 전에 짧은 계획을 씁니다(목표, 고칠 파일, 하지 않을 것, 완료 기준). 모르는 것은 추측하지 말고 묻고, 사람이 확인한 뒤 시작합니다. 여러 파일에 걸친 큰 작업은 계획을 서브에이전트에게 한 번 검토받습니다. 단, **동작이 바뀌지 않는 수정**(오타, 문서·주석 문장, 리뷰 한 줄 반영 등)은 계획 없이 바로 고치고, 무엇을 고쳤는지만 알려 줍니다(12/11 회의, #247).
2. **계획 파일**: 계획은 레포 최상위의 `todo.md`에 **눈에 보이는 동작 하나당 체크박스 하나**로 적습니다. 개인 작업 메모라 커밋하지 않고(`.gitignore`), 코드·테스트·문서·커밋·PR에서 언급하지 않습니다. 개인 스킬·플러그인(Superpowers 등)이 다른 위치(`docs/plans/` 등)에 계획을 쓰라고 해도 이 규칙(`todo.md`)을 따릅니다.
3. **"다음"이라고 하면** `todo.md`에서 체크 안 된 첫 항목 하나만 진행합니다. `todo.md`가 없으면 계획부터 쓰자고 말합니다.
   1. 그 동작을 확인하는 테스트를 하나 쓰고, **의도한 이유로 실패하는지** 먼저 봅니다.
   2. 테스트를 통과시키는 가장 작은 변경만 합니다.
   3. 정리(리팩터링)는 테스트가 통과하는 상태에서만 하고, 동작 변경과 섞지 않습니다.
   4. 관련 테스트와 6장의 빠른 검사를 돌린 뒤 항목에 체크합니다.
   - 테스트 먼저는 **코드 동작을 바꿀 때만**입니다. 문서·측정 스크립트 실행·프롬프트 문구만 바꿀 때는 계획과 6장 검사만 합니다.
   - 프론트는 아직 테스트 도구가 없어서 `tsc`·ESLint와 화면 확인으로 대신하고, 확인할 화면과 동작을 사람에게 알려 줍니다.
4. **커밋**: 커밋하라고 하면 작게 나누고, 리팩터링과 동작 변경을 한 커밋에 섞지 않습니다.

### 문서를 같이 고쳐야 하는 경우

| 바뀐 것 | 함께 고칠 문서 |
| --- | --- |
| API 주소·요청·응답·에러 코드 | `daol_API_명세서.md` (+ 9장 변경 이력) |
| DB 테이블·칸 (1차) | `daol_erd_phase1.dbml`·`daol_erd_phase2.dbml`·`daol_erd.dbml` **세 개 모두** + 마이그레이션 |
| DB 테이블·칸 (2차) | `daol_erd_phase2.dbml` **과** `daol_erd.dbml` **둘 다** + 마이그레이션 |
| DB 테이블·칸 (3차) | `daol_erd.dbml`만 + 마이그레이션 |
| 구조·기술 선택 (서버 구성, 저장소, 인증, 배포 등) | `ARCHITECTURE.md`의 결정 기록 |
| 요구사항 내용·예외·비고 | `requirements.md` (+ 비고 한 줄, 맨 아래 변경 이력) |
| 기능 범위·타겟 | `PRD.md` |
| 실행·설치 방법 | `README.md` |
| 작업 방식·팀 규칙 결정 (AI가 지킬 규칙 포함) | `AGENTS.md` (9장) |

전체 ERD(`daol_erd.dbml`)에서 2·3차 테이블·칸·enum 값은 `[2차]`·`[3차]`로 표시합니다. 2차 기능은 1·2차 ERD(`daol_erd_phase2.dbml`), 3차 기능은 전체 ERD를 기준으로 마이그레이션을 추가합니다. 구현 단계가 바뀌면(예: 12/9 2·3차 조정) 세 ERD의 표시와 포함 여부를 같이 맞춥니다.

### 요구사항을 AI가 고칠 때

- **해도 되는 것**: 회의록·멘토링·PR에서 이미 결정된 내용을 반영하기, 다른 문서(API 명세서·ERD)와 어긋난 표현 맞추기, 오타·문장 정리. 고친 요구사항의 비고에 `- MM/DD 결정 반영: 내용 (출처)`를 남깁니다.
- **팀 결정 없이 하지 않는 것**: 구현 단계(1차/2차/3차)·중요도·구분 변경, 요구사항 추가·삭제, ID 재사용. 필요해 보이면 고치지 말고 사람에게 제안합니다.
- 엑셀 보관본(`docs/planning/archive/`)은 고치지 않습니다.
- 공용 문서(명세서·ERD·요구사항·ARCHITECTURE 등)에서 팀원은 이름만 씁니다(`님` 없음). 새 문장부터 적용하고, 기존 문장은 그 줄을 고칠 때만 바꿉니다. PR·리뷰 코멘트는 그대로 둡니다(12/10 #225 유정 제안).

문서를 고쳤다면 PR 본문에 "고친 문서"를 적습니다. 코드와 문서가 다르면 **문서가 기준**입니다. 다르다는 걸 발견하면 고치기 전에 사람에게 알립니다.

## 4. 기능 이름과 파일 위치

- 기능 이름: `auth`, `user`, `scan`(처방 사진 인식), `prescription`, `guide`, `chat`, `drug`, `notification`(알림). 백엔드 테스트 폴더 이름을 이 목록에 맞춥니다. 프론트 `pages` 슬라이스는 화면 단위로 나누고, 기능과 1:1로 맞는 화면(`scan`, `guide`, `chat` 등)만 기능 이름을 씁니다.
- 공용 코드(`app/core/` 등)의 테스트는 `app/tests/core/`, 같은 기능의 가짜 객체는 그 폴더의 `fakes.py`에 둡니다.
- 새 API: `app/apis/v1/`에 라우터 → `app/apis/v1/__init__.py`에 등록. 새 모델: `app/models/` → `app/core/db/databases.py`의 `TORTOISE_APP_MODELS`에 추가.

## 5. 코드 규칙

### 백엔드
- API 공통 규칙은 명세서 1장을 따릅니다: `/api/v1/` + 복수형 명사, snake_case, 성공 응답은 감싸지 않음, 시각은 KST.
- 에러는 항상 `{ "code": "...", "message": "..." }` 형식입니다(명세서 1-1). `message`는 화면에 그대로 띄울 한국어 문장이고, 입력 오류는 `fields`에 칸별 사유를 담습니다.
- **다른 회원의 데이터 요청은 403이 아니라 404**로 응답합니다.
- Python 3.13. PR 전에 Ruff 검사·포맷과 pytest를 통과해야 합니다(CI가 같은 것을 확인합니다).
- DB 칸·테이블 변경은 **새 마이그레이션 파일로만** 합니다(`uv run aerich migrate --name 설명`). `0_..._init.py` 등 이미 있는 마이그레이션 파일은 고치지 않고, 번호가 겹치면 나중에 머지되는 쪽이 다시 생성합니다.
- 패키지는 `uv add --group app`(AI 워커는 `ai`, 개발 도구는 `dev`)으로 추가합니다. pip를 직접 쓰지 않습니다(`uv.lock`이 안 바뀌면 CI의 `uv sync --frozen`이 실패).
- 테스트에서 CLOVA·Claude·OpenAI·카카오를 **실제로 부르지 않습니다.** 가짜 객체(`fakes.py`)나 저장해 둔 응답(fixture)을 씁니다.
- 새 API는 `Depends(get_request_user)`를 씁니다(추가 정보 입력 전이면 403 `PROFILE_REQUIRED`). 예외 API(`/auth/*`, `GET /users/me`, `POST /users/me/profile`, 파트너 쪽 API 3개(명세 7-G), `DELETE /users/me`(파트너도 탈퇴, #356))만 `get_logged_in_user`를 씁니다. API 테스트에서 회원을 만들 때는 `User.create(..., is_profile_completed=True)`로 만들고, 입력 전 흐름을 볼 때만 뺍니다.
- LLM은 모두 `claude-haiku-5-5`를 사용합니다. 복약 가이드만 effort `high`, 나머지는 `low`입니다(12/19 결정, `docs/guide_model_comparison.md` 4-4). 키 이름은 `ANTHROPIC_API_KEY`·`OPENAI_API_KEY`입니다.

### 프론트
- 한 화면에서만 쓰는 코드는 `pages/화면이름/` 안에 두고, 나머지 폴더·가져오기 규칙은 `frontend/README.md`를 따릅니다.
- API는 항상 `shared/api/client.ts`를 거쳐 상대 경로 `/api/v1/...`로 부릅니다. 액세스 토큰은 메모리에만 둡니다.
- 화면 번호와 문구는 와이어프레임 기준입니다. 지원 브라우저는 크롬입니다.

## 6. 확인 명령 (설치·서버 실행은 README.md)

- 처음이면 README 3장대로 의존성과 훅을 설치합니다. 백엔드 테스트에는 `uv sync --group app`이면 충분합니다(`dev` 묶음은 기본 포함, `--all-groups`는 ai 묶음까지 받아서 무거움).
- **훅이 검사를 강제합니다(`.pre-commit-config.yaml`).** 커밋하면 이미 있는 마이그레이션 파일 고치기 막기, Ruff와 (`frontend/`가 바뀌면) `tsc`·ESLint, 푸시하면 백엔드 pytest가 돌고, 통과하지 못하면 막힙니다. 사람이 시키지 않는 한 `--no-verify`로 건너뛰지 않습니다.
- 푸시와 `run_test.sh`는 DB 컨테이너가 꺼져 있으면 실패합니다. 먼저 `docker compose up -d db`를 실행합니다.

```bash
./scripts/ci/run_test.sh              # 테스트
./scripts/ci/code_formatting.sh       # Ruff 자동 수정 + 포맷 (CI: ruff check, ruff format --check)
npm --prefix frontend run typecheck   # 프론트 타입 검사
npm --prefix frontend run lint        # 프론트 ESLint
cd frontend && npm run dev            # 프론트 (VITE_USE_MOCK=true면 백엔드 없이 확인)
```

## 7. 절대 하지 않는 것

### 서비스 안전 (의료 정보)
- 가이드·챗봇·예시 값에 **처방에 없는 약**을 넣지 않습니다.
- **복용 중단·용량 변경 권유**, 진단·처방처럼 읽히는 표현을 쓰지 않습니다.
- 가이드에는 **출처와 면책 문구**를 반드시 넣습니다.
- 챗봇은 **응급 안내를 AI 답변보다 먼저** 보여 주고, 처방 변경 질문에는 답하지 않습니다.
- 회원이 확인하기 전에는 처방을 저장하거나 시간표를 계산하지 않습니다.
- 약 정보는 `drugs` 테이블(식약처 공공데이터)과 RAG 근거에서만 가져옵니다. AI가 알고 있는 지식으로 효능·주의사항을 지어내지 않습니다(예시·시드 데이터도 마찬가지).
- OCR 줄은 `mask_lines()`, 챗봇 질문은 `mask_text()`를 거친 뒤에 저장하거나 LLM에 보냅니다(NFR-004).

### 레포·보안
- `main`·`dev`에 직접 push하지 않습니다. 브랜치는 최신 `dev`에서 `feat/`·`fix/`·`docs/`, `refactor/` 등으로 땁니다. 이슈가 있으면 `이슈번호-이름`(예: `docs/73-sdlc-files`), 이슈 없이 바로 PR이면 `이름`만 씁니다. PR을 위해 이슈를 새로 만들지 않습니다.
- 커밋·푸시 전에 최신 `dev`를 받아(`git pull origin dev`) 충돌을 정리합니다. `dev`와 충돌 난 PR은 CI가 돌지 않아 리뷰 알림도 가지 않습니다. 머지 안 된 다른 PR 위에 브랜치를 땄으면 PR 본문 맨 위에 `#번호 위에 올린 PR`이라고 적습니다.
- API 키·비밀번호·`.env` 파일, 실제 처방전 이미지 같은 개인정보는 커밋하지 않습니다.
- `.env` 파일(루트 `.env`, `envs/.prod.env`, `frontend/.env.local` 등)은 읽거나 출력·검색하지 않습니다. 필요한 키 이름은 `envs/example.*.env`, `frontend/.env.example`을 보고, 값이 필요하면 사람에게 요청합니다. (Claude Code는 `.claude/settings.json`에서도 막아 둠. 이 설정은 레포 최상위 폴더(`.claude/`가 있는 곳, 로컬 폴더 이름은 달라도 됨)에서 Claude Code를 열었을 때만 적용되니, Claude Code는 꼭 레포 최상위 폴더에서 열어 주세요)
- 다른 사람 담당 섹션(명세서의 `담당 START~END` 밖)이나 다른 사람 담당 코드는 고치지 않고, 의견으로 남깁니다.
- 요청받지 않은 파일을 지우거나 크게 바꾸지 않습니다. 필요하면 먼저 묻습니다.

## 8. 막혔을 때

- 같은 에러가 세 번 나면 코드를 더 고치기 전에 설계(`ARCHITECTURE.md`)부터 다시 봅니다.
- 문서에 답이 없는 결정은 혼자 정하지 말고 사람에게 묻습니다. 정해지면 회의록이나 `ARCHITECTURE.md`에 남깁니다.

## 9. 이 파일 관리

- 짧게 유지합니다(200줄 이하). 자세한 내용은 문서에 두고 여기서는 링크만 겁니다.
- AI가 같은 실수를 두 번 하면 그 실수를 막는 규칙을 **한 줄** 추가합니다.
- 결정이 바뀌면 그 결정을 반영하는 **같은 PR에서** 이 파일도 고칩니다.
- 결정을 적을 때는 날짜와 근거(회의록·PR·측정 결과 경로)를 같이 적습니다. 예: `(12/2 회의, #234)`
- 특정 폴더에만 해당하는 규칙이 생기면 그 폴더에 `AGENTS.md`를 두고, Claude Code도 읽도록 같은 폴더에 `@AGENTS.md` 한 줄짜리 `CLAUDE.md`를 둡니다.
