# REQ-NFR-013 가이드 캐싱·일관성 평가 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 같은 입력으로 만든 복약 가이드는 LLM을 다시 부르지 않고 저장된 내용을 재사용하고, 캐시를 끈 생성 결과로 일관성을 수치로 평가합니다.

**Architecture:** 새 모듈 `app/services/guide_cache.py`가 입력 해시 계산·재사용 후보 조회·내용 옮겨 쓰기를 맡고, `guide_service.run_guide_generation()`이 LLM 호출 전에 이를 부릅니다. 재사용한 내용도 검증(`verify_guide`)을 다시 거칩니다. 평가는 `compare_models.py`가 저장한 JSON을 읽는 스크립트로 합니다(Claude 호출 없음).

**Tech Stack:** Python 3.13, FastAPI, Tortoise ORM, pytest(`tortoise.contrib.test.TestCase`), hashlib, difflib

**Spec:** `docs/superpowers/specs/2026-12-11-nfr-013-guide-cache-design.md`

## Global Constraints

- 브랜치 `feat/guide-cache`. 따라온 커밋 안 된 수정(`app/repositories/scan_repository.py`, `app/tests/scan/test_scan_repository.py`, `scripts/encrypt_scan_rows.py`)은 **커밋에 넣지 않습니다** — 항상 파일을 지정해 `git add`.
- 새 DB 칸·마이그레이션·Redis 없음. `guides.input_hash`(char 64, 이미 있음)만 씁니다.
- 테스트에서 Claude를 실제로 부르지 않습니다(가짜 작성기 `FakeWriter`).
- 키에 회원 정보·용량·횟수·날짜를 넣지 않습니다. 재사용은 회원 구분 없이 합니다.
- 재사용 대상 상태: `completed`, `completed_with_replacements`, `content`가 NULL 아님, `guide_type=medication`.
- 로그: `guide cache hit: guide_id=%s source_guide_id=%s`, `guide cache miss: guide_id=%s` (INFO).
- 공용 문서에서 팀원은 이름만(`님` 없음). 명세 7-7(유정 담당)은 고치지 않습니다.
- PR 전: `./scripts/ci/code_formatting.sh`, `./scripts/ci/run_test.sh`(먼저 `docker compose up -d db`).

## Review Focus

1. 재사용한 가이드의 `prescription_item_id`가 원래 가이드 값으로 남는 경우 → 지금 처방 값이어야 함 (Task 1 `test_reuse_content_remaps_item_ids`)
2. 원본 가이드의 `check` 값(검증 결과·대체 표시)이 그대로 따라오는 경우 → `None`으로 비우고 다시 검증 (Task 1 `test_reuse_content_clears_checks`, Task 2 `test_cache_hit_runs_verify_again`)
3. 원본 가이드 행의 `content`가 재사용 뒤 함께 바뀌는 경우(얕은 복사) → 원본은 그대로 (Task 1 `test_reuse_content_does_not_touch_source`)
4. 공공데이터가 갱신된 약(같은 `drug_id`, 다른 `data_fetched_at`·원문) → 캐시 안 걸림 (Task 1 `test_hash_changes_with_public_data`)
5. 자기 자신(지금 `generating`인 행, 또는 '다시 시도' 중 같은 행)을 후보로 고르는 경우 → 제외 (Task 1 `test_find_skips_self_and_unfinished`)

---

### Task 1: 캐시 모듈 `guide_cache.py`

**Files:**
- Create: `app/services/guide_cache.py`
- Test: `app/tests/guide/test_guide_cache.py`

**Interfaces:**
- Consumes: `MedicationDrug`(`app/services/medication_guide.py:60`), `PromptRef`·`GUIDE_MEDICATION_V1`(`app/core/llm/prompts.py`), `Guide`, `GuideStatus`, `GuideType`
- Produces:
  - `guide_input_hash(drugs: list[MedicationDrug], *, prompt: PromptRef, model: str) -> str` — 64자 소문자 hex
  - `async find_cached_content(input_hash: str, *, exclude_guide_id: int) -> tuple[int, dict[str, Any]] | None` — `(원본 guide_id, content)`
  - `reuse_content(content: dict[str, Any], drugs: list[MedicationDrug]) -> dict[str, Any]`

- [ ] **Step 1: 실패하는 테스트 작성** (`test_guide_cache.py`, 순수 함수는 일반 함수, DB는 `TestCase` 클래스)

```python
def drug(item_id=1, **kw):  # 기본: 공공데이터 있는 약
    base = dict(prescription_item_id=item_id, drug_name="아모잘탄정", has_public_data=True, drug_id=10,
                data_source=DrugDataSource.EASY_DRUG, data_fetched_at=date(2026, 11, 20),
                precautions="어지러움이 나타날 수 있습니다.", side_effects=None)
    return MedicationDrug(**{**base, **kw})

def test_hash_is_64_hex_and_stable():
    h = guide_input_hash([drug()], prompt=GUIDE_MEDICATION_V1, model="claude-haiku-5-5")
    assert re.fullmatch(r"[0-9a-f]{64}", h)
    assert h == guide_input_hash([drug()], prompt=GUIDE_MEDICATION_V1, model="claude-haiku-5-5")

def test_hash_ignores_prescription_item_id():
    assert hash_of([drug(1)]) == hash_of([drug(99)])

def test_hash_changes_with_public_data():
    assert hash_of([drug()]) != hash_of([drug(data_fetched_at=date(2026, 12, 1))])
    assert hash_of([drug()]) != hash_of([drug(precautions="다른 원문")])

def test_hash_changes_with_prompt_model_and_order():
    a, b = drug(1, drug_id=10), drug(2, drug_id=11, drug_name="리바로정")
    assert hash_of([a, b]) != hash_of([b, a])
    assert guide_input_hash([a], prompt=GUIDE_MEDICATION_V1, model="m1") != guide_input_hash([a], prompt=GUIDE_MEDICATION_V1, model="m2")
    assert guide_input_hash([a], prompt=GUIDE_MEDICATION_V1, model="m1") != guide_input_hash([a], prompt=PromptRef(PromptKind.GUIDE_MEDICATION, "v2"), model="m1")

def test_reuse_content_remaps_item_ids():
    out = reuse_content(content_for(item_ids=[1, 2]), [drug(501), drug(502, drug_id=11)])
    assert [d["prescription_item_id"] for d in out["drugs"]] == [501, 502]

def test_reuse_content_clears_checks():
    # cautions·side_effects·see_doctor_if 항목의 check가 모두 None
def test_reuse_content_does_not_touch_source():
    # 원본 dict의 prescription_item_id·check가 그대로

class FindCachedContentTest(TestCase):
    # 준비: 같은 input_hash로 medication 가이드 여러 행 (다른 회원 포함)
    async def test_find_returns_latest_finished(self): ...      # completed·completed_with_replacements 중 updated_at 최신
    async def test_find_skips_self_and_unfinished(self): ...    # exclude_guide_id, generating·verifying·failed, content NULL → None
    async def test_find_ignores_other_hash_and_lifestyle(self): ...
    async def test_find_reuses_other_users_guide(self): ...
```

`hash_of(drugs)`·`content_for(item_ids)`는 테스트 파일 안 도우미(`content_for`는 약마다 `cautions`에 `check: {"status": "verified"}`를 넣은 7-1 모양).

- [ ] **Step 2: 실패 확인** — Run: `uv run pytest app/tests/guide/test_guide_cache.py -v` / Expected: `ImportError` (guide_cache 없음)

- [ ] **Step 3: 구현** — `app/services/guide_cache.py`
  - 해시: `{"kind", "version", "model", "drugs": [MedicationDrug에서 prescription_item_id 뺀 dict]}`를 `json.dumps(..., ensure_ascii=False, sort_keys=True, default=str)` → `hashlib.sha256(...).hexdigest()`. enum은 `.value`, date는 ISO 문자열.
  - 조회: `Guide.filter(input_hash=..., guide_type=MEDICATION, status__in=[COMPLETED, COMPLETED_WITH_REPLACEMENTS], content__isnull=False).exclude(id=exclude_guide_id).order_by("-updated_at").first()`
  - 옮겨 쓰기: `copy.deepcopy` 후 `drugs[i]["prescription_item_id"] = drugs_now[i].prescription_item_id`, 세 목록 항목의 `check`를 `None`으로. 약 개수가 다르면 `ValueError`(해시가 같으면 생기지 않지만 방어).
  - 모듈 docstring에 REQ-NFR-013과 "키에 회원 정보·용량 없음" 한 줄.

- [ ] **Step 4: 통과 확인** — Run: `uv run pytest app/tests/guide/test_guide_cache.py -v` / Expected: 모두 PASS

- [ ] **Step 5: 커밋**

```bash
git add app/services/guide_cache.py app/tests/guide/test_guide_cache.py
git commit -m "feat: 복약 가이드 입력 해시·재사용 후보 찾기 (NFR-013)"
```

---

### Task 2: 가이드 생성에 캐시 연결

**Files:**
- Modify: `app/services/guide_service.py` (`run_guide_generation`, `_write_medication`)
- Test: `app/tests/guide/test_guide_generation.py` (`MedicationGenerationTest`에 추가)

**Interfaces:**
- Consumes: Task 1의 세 함수, `config.LLM_MODEL`, `GUIDE_MEDICATION_V1`
- Produces: `async run_guide_generation(guide_id: int, writer: MedicationWriter | None = None, *, use_cache: bool = True) -> None` — 이후 GUIDE-005 '다시 만들기'가 `use_cache=False`로 부름. `start_guide_generation`·`retry_guides`가 등록하는 작업은 기본값(True) 그대로.

- [ ] **Step 1: 실패하는 테스트 작성** — 기존 `MedicationGenerationTest` 셋업(Case 01, 아모잘탄만 공공데이터)을 그대로 쓰고, 두 번째 처방은 `seed.create_seed_prescription(다른_회원, 1, {...})`로 같은 약 구성을 만듦

```python
async def test_saves_input_hash(self):
    await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
    assert len((await Guide.get(id=self.guide_id)).input_hash) == 64

async def test_cache_hit_skips_llm(self):
    await run_guide_generation(self.guide_id, FakeWriter(LLM_TEXT))
    second_id = await self._second_guide()             # 다른 회원, 같은 약
    writer = FakeWriter(LlmCallFailed("api"))           # 불리면 실패하도록
    await run_guide_generation(second_id, writer)
    second = await Guide.get(id=second_id)
    assert writer.drugs == []                           # 작성기 안 불림
    assert second.status == GuideStatus.COMPLETED
    assert second.content["drugs"][0]["cautions"][0]["text"] == "어지러울 수 있어요."
    assert [d["prescription_item_id"] for d in second.content["drugs"]] == [지금 처방 item id들]

async def test_cache_hit_runs_verify_again(self):
    # patch("app.services.guide_service.verify_guide", wraps=verify_guide) 로 두 번째 실행에서도 호출됨 확인

async def test_use_cache_false_calls_llm(self):
    ...
    await run_guide_generation(second_id, writer, use_cache=False)
    assert writer.drugs != []

async def test_failed_guide_not_reused(self):
    await run_guide_generation(self.guide_id, FakeWriter(LlmCallFailed("api")))
    second_id = await self._second_guide()
    writer = FakeWriter(LLM_TEXT)
    await run_guide_generation(second_id, writer)
    assert writer.drugs != []
```

- [ ] **Step 2: 실패 확인** — Run: `uv run pytest app/tests/guide/test_guide_generation.py -v -k "hash or cache or reused"` / Expected: FAIL (`input_hash` None, `use_cache` 인자 없음)

- [ ] **Step 3: 구현**
  - `_write_medication(guide, writer, *, use_cache: bool)`: 약 목록을 만든 직후 `input_hash = guide_input_hash(drugs, prompt=GUIDE_MEDICATION_V1, model=config.LLM_MODEL)` 계산 → `Guide.filter(id=guide.id).update(input_hash=input_hash)`(상태·updated_at은 건드리지 않음) → `use_cache`이면 `find_cached_content(input_hash, exclude_guide_id=guide.id)`; 적중이면 hit 로그 후 `reuse_content(...)`를 반환값의 content로, 아니면 miss 로그 후 지금처럼 `writer.write` + `build_content`.
  - 적중 경로도 반환 뒤 기존 `VERIFYING → _verify_medication` 흐름을 그대로 탑니다(별도 분기 없음).
  - 작성기 생성(`_medication_writer()`)은 캐시 미적중일 때만 필요하므로, `writer or _medication_writer()`를 미적중 분기 안으로 옮겨 API 키가 없어도 적중이면 완료되게 합니다. `test_no_api_key_marks_failed`가 계속 통과하는지 확인(첫 생성이라 미적중 → 실패 유지).
  - docstring에 `use_cache` 한 줄(GUIDE-005 '다시 만들기'는 False).

- [ ] **Step 4: 통과 확인** — Run: `uv run pytest app/tests/guide -v` / Expected: 전부 PASS (기존 테스트 포함)

- [ ] **Step 5: 커밋**

```bash
git add app/services/guide_service.py app/tests/guide/test_guide_generation.py
git commit -m "feat: 같은 입력의 복약 가이드는 LLM 없이 재사용하고 다시 검증 (NFR-013)"
```

---

### Task 3: 일관성 평가 스크립트와 결과 문서

**Files:**
- Create: `scripts/llm/measure_consistency.py`
- Create: `docs/consistency.md`
- Test: `app/tests/guide/test_measure_consistency.py`

**Interfaces:**
- Consumes: `compare_models.py`가 저장한 JSON(`{model, case, run, content, status, ...}`), 파일 이름 `{모델}_case{N}_{회차}.json`
- Produces (스크립트 안 순수 함수, 테스트 대상):
  - `shape(content: dict) -> tuple[tuple[int, int, int], ...]` — 약마다 `(len(cautions), len(side_effects), len(see_doctor_if))`
  - `structure_agreement(contents: list[dict]) -> int` — 가장 많이 나온 `shape`와 같은 회차 수
  - `text_similarity(contents: list[dict]) -> float` — 같은 `item_id` 문장끼리(side_effects는 `symptom + what_to_do`) 회차 쌍별 `difflib.SequenceMatcher.ratio()` 평균, 0~1. 한쪽에만 있는 item_id는 0으로 셈
  - `group_runs(run_dir: Path) -> dict[tuple[str, int], list[dict]]` — `(model, case)` → 회차 순 JSON 목록
  - `report(groups, title: str) -> str` — 마크다운 표: 모델 | 케이스 | 회차 수 | 구조 일치(예 `4/5`) | NFR-017 기준(회차의 80% 이상 → `통과`) | 문장 유사도(소수 둘째 자리) | 검증 통과(`status`가 completed·completed_with_replacements인 회차 수)

- [ ] **Step 1: 실패하는 테스트 작성**

```python
def test_shape_counts_items_per_drug(): assert mc.shape(guide([2, 1, 0], [0, 0, 0])) == ((2, 1, 0), (0, 0, 0))
def test_structure_agreement_takes_most_common(): assert mc.structure_agreement([a, a, a, b, a]) == 4
def test_text_similarity_same_is_one(): assert mc.text_similarity([a, a]) == 1.0
def test_text_similarity_missing_item_counts_zero(): assert mc.text_similarity([one_item, empty]) == 0.0
def test_report_marks_pass_at_80_percent(): assert "4/5" in md and "통과" in md
def test_group_runs_orders_by_run(tmp_path): ...  # 파일 3개를 거꾸로 써도 run 1,2,3 순
```

`guide(...)`는 테스트 파일 안 도우미(7-1 content 모양으로 문장 개수만큼 채움). `from scripts.llm import measure_consistency as mc`(test_measure_verify.py와 같은 방식).

- [ ] **Step 2: 실패 확인** — Run: `uv run pytest app/tests/guide/test_measure_consistency.py -v` / Expected: ImportError

- [ ] **Step 3: 구현** — 모듈 docstring은 `measure_verify.py` 형식(REQ-NFR-013, 담당 채민, 캐시를 거치지 않은 결과라는 점, 실행 예). CLI: `--runs`(필수, 폴더), `--out`(기본 출력 없음 → stdout). DB·Claude 호출 없음.

- [ ] **Step 4: 통과 확인** — Run: `uv run pytest app/tests/guide/test_measure_consistency.py -v` / Expected: PASS

- [ ] **Step 5: 저장된 결과로 1차 측정** — Run: `uv run python scripts/llm/measure_consistency.py --runs docs/guide_model_runs/2026-12-08_guide_medication_v1` / Expected: 모델 2 × 케이스 6 = 12줄 표. 이 표를 `docs/consistency.md`에 옮기고, 위에 "측정 방법(캐시 끔, compare_models 저장 결과)", "12/08 결과는 회차 3번이라 예비 측정, 정식은 `compare_models.py --repeat 5` 실행 뒤 갱신(키 필요, 사람이 실행)"을 적습니다. 숫자는 실제 출력만 씁니다.

- [ ] **Step 6: 커밋**

```bash
git add scripts/llm/measure_consistency.py app/tests/guide/test_measure_consistency.py docs/consistency.md
git commit -m "feat: 가이드 일관성 평가 스크립트와 예비 측정 결과 (NFR-013)"
```

---

### Task 4: 문서 반영과 최종 확인

**Files:**
- Modify: `docs/planning/requirements.md` (REQ-NFR-013 비고, 맨 아래 변경 이력)
- Modify: `ARCHITECTURE.md` (D3 Redis 줄 또는 D7 아래 "캐시" 한 단락, 6장 남은 결정 표의 "Redis 캐싱" 줄, 변경 이력)

- [ ] **Step 1: requirements.md** — NFR-013 비고에 `- 12/11 결정 반영: 복약 가이드는 입력 해시(guides.input_hash, 약·공공데이터·프롬프트 버전·모델)가 같으면 저장된 내용을 재사용하고 검증은 다시 함. Redis·시맨틱 캐시·챗봇 캐시는 하지 않음. 평가는 docs/consistency.md (출처: 채민 PR)`. 본문·단계·상태 칸은 그대로. 변경 이력 표에 `| 2026-12-11 | REQ-NFR-013 | 비고에 DB 입력 해시 캐시와 일관성 평가 문서 추가. 본문은 그대로 | 채민 PR |`.
- [ ] **Step 2: ARCHITECTURE.md** — 결정 내용: Redis 대신 `guides.input_hash`로 캐시(새 인프라 없음), 키에서 용량·회원 정보 제외 + 재사용 뒤 다시 검증, 회원 간 재사용(내용은 약 정보뿐). 6장 "배포용 Claude 모델, Redis 캐싱" 줄은 "Redis·시맨틱 캐시 필요 여부"로 바꾸되 담당(박유정)·시기는 그대로. 변경 이력 한 줄.
- [ ] **Step 3: 확인 명령** — Run: `docker compose up -d db` 후 `./scripts/ci/code_formatting.sh` 와 `./scripts/ci/run_test.sh` / Expected: Ruff 변경 없음(있으면 해당 파일만 add), 테스트 전부 통과
- [ ] **Step 4: 커밋**

```bash
git add docs/planning/requirements.md ARCHITECTURE.md docs/superpowers/specs/2026-12-11-nfr-013-guide-cache-design.md docs/superpowers/plans/2026-12-11-nfr-013-guide-cache.md
git commit -m "docs: NFR-013 캐시 결정을 요구사항·ARCHITECTURE에 남기기"
```

- [ ] **Step 5: PR 본문에 남길 것** (PR 생성·push는 사용자 확인 뒤) — 고친 문서 목록, 명세 7-7 처리 순서에 "2-1. 입력 해시 계산·저장, 같은 해시의 완성 가이드가 있으면 LLM 대신 재사용(다시 만들기는 제외)"을 넣자는 **유정 담당 구역 제안**, 정식 측정(`--repeat 5`)은 키 필요해 남은 일.
