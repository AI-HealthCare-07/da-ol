# REQ-NFR-013 가이드 캐싱·일관성 평가 — 짧은 설계

- 날짜: 2026-12-11 · 담당: 채민 · 브랜치: `feat/guide-cache` (최신 `dev`에서 땀)
- 요구사항: REQ-NFR-013(2차). 관련: REQ-NFR-017(1차 템플릿 고정), REQ-GUIDE-005('다시 만들기'는 캐시 무시)

## 왜

- 같은 처방이면 같은 안내가 나와야 믿을 수 있습니다. temperature는 API가 막아서 쓸 수 없으니(ARCHITECTURE D7), 멘토링(3주차 질문 7)에서 권한 대로 **캐시로 해결**합니다.
- 같은 입력이면 LLM을 다시 부르지 않으므로 비용·대기 시간도 줄어듭니다.

## 범위

- **함**: 복약 가이드의 "완전히 같은 입력" 캐시(DB `guides.input_hash`), 캐시를 끈 상태의 일관성 평가 스크립트와 결과 문서
- **안 함**: Redis, 시맨틱·성분명 캐시(유정이 데이터를 보고 정할 항목, ARCHITECTURE 남은 결정), 챗봇 캐시(챗봇은 아직 가짜 응답), 생활습관 가이드(생성 미연동), '다시 만들기' 버튼 자체(GUIDE-005)
- **실패로 보는 것**: 다른 약이나 다른 공공데이터로 만든 문장이 섞여 나오는 것, 다른 회원의 정보가 보이는 것

## 접근 방법 (A를 고름)

| 안 | 내용 | 장단점 |
| --- | --- | --- |
| **A (선택)** | 입력 해시 → 같은 해시로 완성된 가이드 `content`를 복사 | 새 칸·마이그레이션 없음, 가장 안전. 적중은 입력이 완전히 같을 때만 |
| B | 약 목록만 해시 → LLM 문장을 따로 저장해 재사용 | 적중률 높음. 새 칸·ERD·명세 변경 필요 |
| C | Redis | 배포에서 뺐고(D3) 유정 결정 항목이라 제외 |

## 설계

**1. 캐시 키 (`input_hash`, sha256 64자)** — 가이드 `content`를 결정하는 값만 넣습니다.
- 가이드 종류(`medication`), 프롬프트 버전, 모델
- 약 순서대로 `MedicationDrug`에서 `prescription_item_id`를 뺀 값: `drug_id`, `drug_name`, `has_public_data`, `data_source`, `data_fetched_at`, `precautions`, `side_effects`
- 용량·횟수·날짜는 `content`에 들어가지 않으므로 키에서 뺍니다(내 판단: 그래서 용량만 다른 처방도 적중). 대신 아래 3번에서 검증을 다시 돌립니다.
- 회원 정보는 LLM 입력에도, 키에도 없습니다.

**2. 생성 흐름 (`run_guide_generation`)**
1. 확정 처방 → `MedicationDrug` 목록 → 키 계산, 이 가이드 행에 `input_hash` 저장(캐시 적중 여부와 상관없이)
2. `use_cache=True`이면 같은 `input_hash`, `guide_type=medication`, 상태 `completed`·`completed_with_replacements`, `content`가 있는 다른 가이드 중 가장 최근 것을 찾습니다. 회원 구분 없이 찾습니다(내 판단: `content`는 약 정보뿐이라 개인정보 없음).
3. 적중: 복사한 `content`의 `drugs[i].prescription_item_id`를 지금 처방의 값으로 바꾸고, `check` 값은 비운 뒤 **검증(`verify_guide`)·대체를 그대로 다시 실행**합니다. LLM은 부르지 않습니다.
4. 실패: 지금과 같이 LLM으로 생성합니다.
- `use_cache` 인자를 둡니다. '다시 시도'(7-2)는 캐시를 사용하고, 나중에 만들 '다시 만들기'(GUIDE-005)는 `use_cache=False`로 부릅니다.
- 적중·실패는 앱 로그에 `guide cache hit/miss: guide_id=…`로만 남깁니다(새 칸 없음).

**3. 일관성 평가 (`scripts/llm/measure_consistency.py`)**
- `compare_models.py --repeat 5`가 저장한 JSON 폴더를 읽습니다. Claude는 부르지 않고, 캐시를 거치지 않은 생성 결과입니다.
- 케이스마다 잼: ① **구조 일치** = 약별 항목 개수(cautions·side_effects·see_doctor_if)가 가장 많이 나온 모양과 같은 회차 수(NFR-017 기준: 5번 중 4번 이상), ② **내용 유사도** = 같은 자리 문장끼리 `difflib` 비율 평균, ③ 검증 통과 회차 수
- 결과 표를 `docs/consistency.md`에 남깁니다. 실제 호출(`compare_models.py` 기본 케이스 6건 × 5번)은 사람이 키를 넣고 한 번 돌립니다. 그 전에는 이미 저장된 12/08 결과(케이스당 3번)로 먼저 계산해 둡니다.

**4. 테스트 (`app/tests/guide/`)** — 실제 LLM 없이 가짜 작성기로
- 같은 입력이면 같은 키, 공공데이터 날짜·프롬프트 버전이 바뀌면 다른 키, 용량만 다르면 같은 키
- 적중 시 작성기가 불리지 않음 + `prescription_item_id`가 바뀜 + 검증이 다시 돎, `use_cache=False`이면 불림, 실패·생성 중 가이드는 재사용하지 않음
- 평가 스크립트의 계산 함수 단위 테스트

**5. 함께 고칠 문서**
- `requirements.md` NFR-013 비고(결정 반영) + 변경 이력
- `ARCHITECTURE.md` 결정 기록(Redis 대신 DB 칸으로 캐시, 키 구성)
- API 명세 7-7 처리 순서에 캐시 단계 추가가 필요함 → 담당(유정) 구역이라 **PR 의견으로 제안만** 합니다.
- 전체 ERD `guides.input_hash` 메모는 지금 설명과 맞아서 그대로 둡니다.

## 리뷰 반영 (12/11)

- 키에 가이드 내용 규칙 버전(`MEDICATION_CONTENT_VERSION`)을 넣음. `medication_guide.py`의 항목 수·출처 이름 등을 바꾸면 올림
- 다시 쓰는 대상은 `completed`만. 대체(`completed_with_replacements`)는 그 처방의 검증 결과가 섞여 있어서 제외
- 다시 쓰기 전에 지금 처방으로 검증해 실패 사유가 있거나 옮겨 쓰기 중 오류가 나면 버리고 LLM으로 새로 만듦([다시 시도]가 같은 캐시로 계속 실패하지 않게)

## 만드는 사람에게 맡기는 것

- 해시 직렬화 방식(정렬된 JSON 권장), 함수 이름·파일 위치(`app/services/guide_cache.py` 권장)
- 평가 문서의 표 모양
