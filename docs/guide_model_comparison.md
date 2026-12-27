# 복약 가이드 모델 비교 (이슈 #72)

> 작성: 박유정 · 측정일: 2026-12-08 · 기준: `dev` (커밋 `f6faf1d`)
> 4-3 effort 비교: 측정일 2026-12-12 · 기준 `dev` (커밋 `e6e5284`)
> 11/27 회의 안건 8에 따라 개발 단계는 Haiku를 사용하고, 배포 모델은 고도화 주간에 Haiku와 Sonnet을 비교 후 결정합니다. 멘토 피드백을 반영해 프롬프트 버전별 실행 결과도 함께 기록합니다.

## 1. 결론

**복약 가이드는 Haiku high(`claude-haiku-5-5`, effort `high`)로 정합니다.** 처방 인식·생활습관 가이드·챗봇은 Haiku low 그대로입니다. (12/19 팀장 결정, 5주차 멘토링 안건 1, 4-4 결과 기준) 12/17에는 Sonnet low로 정했으나, 응답 시간은 기다리는 화면으로 풀 수 있다는 멘토링 의견에 따라 v2에서 Haiku high를 다시 재고 바꿨습니다. 아래 목록은 12/17까지의 근거입니다.

- 프롬프트 "지킬 것" 준수도는 Sonnet이 높습니다. 위반 문장은 Haiku의 경우 337문장 중 복용 중단 권유 29건, 다른 약물·계열명 25건, 금기 단정 11건이며, Sonnet은 336문장 중 약물 종류·계열명 4건입니다. `case 1`에서 Sonnet이 사이클로스포린 대신 "다른 약을 드시고 있으면 알려 주세요"라고 작성한 것도 프롬프트 기준과 일치합니다.
- 검증 규칙 오탐은 Haiku 4문장, Sonnet 2문장이며 음주 안내와 "끊은 뒤에도"·"중단한 뒤에도" 설명 문장입니다. 검증 규칙이 "드시는 것을 멈추고" 8문장을 미탐지해 Haiku 통과 3회 수치는 실제보다 높게 집계되었습니다.
- 호출당 비용은 Haiku `$0.0021`, Sonnet `$0.0415`로 약 20배 차이입니다. 호출 모델은 프롬프트별로 지정하므로(`prompt_model()`, #313) 복약 가이드만 Sonnet으로 바꿔도 처방 인식(구조화)은 Haiku를 유지합니다. 처방 인식 정확도는 Haiku 기준으로만 측정했습니다(`docs/ocr_service_comparison.md`).
- effort 비교(4-3)에서 Haiku high의 통과 수는 Sonnet low와 같은 14회였지만, 18번 중 12번이 가이드 시간 제한 30초를 넘었습니다. Haiku medium과 Sonnet medium은 low보다 통과 수가 늘지 않았습니다. 이때는 두 모델 모두 `low`를 유지했습니다(12/19에 바뀜, 4-4).
- Haiku low 통과 2회(case 8)는 모두 원문의 "복용을 즉각 중지"를 "멈추지 말고"로 반대로 쓴 문장이라, 실제로 쓸 수 있는 통과는 0회입니다(6장).
- 프롬프트 v2(`verify_rules_v5`)에서 Haiku low 대체는 18회에서 14회로, 대체 문장은 64개에서 34개로 줄었습니다. 중단·변경 권유는 43건에서 12건으로 줄었지만 처방에 없는 약 이름은 28건에서 25건으로 거의 같습니다(5장).
- v2 Sonnet low 통과 16회 중 1회(case 4)에는 "많이 먹거나 오래 계속 먹지 마세요"가 있으나 검증 규칙이 탐지하지 못했습니다. 실제로 쓸 수 있는 통과는 15회입니다(6장).

## 2. 비교 대상

| 모델 | 가격(100만 토큰당, 입력 / 출력) | 설정 |
| --- | --- | --- |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | $0.10 / $0.50 (프롬프트 10만 토큰 이하) | 지금 개발 모델, `effort: low` |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | $2.00 / $10.00 | `effort: low` |

가격 출처: [Anthropic 가격표](https://www.anthropic.com/pricing)

## 3. 측정 방법

- 대상: 복약 가이드(`guide_medication_v1`). 생활습관 가이드는 생성 연동 전이라 비교에서 제외합니다.
- 처방: `scripts/seed_data.json` 가상 처방 6건(case 1·2·4·5·7·8). 약 2~4개, 공공데이터와 일치하지 않는 약(case 8) 포함.
- 반복: 케이스·모델마다 3번 호출합니다. 같은 입력에도 문장이 달라지기 때문입니다.
- 검증 결과: 실제 서비스와 같은 `verify_guide()`로 검증합니다. 단, 비교 스크립트는 상표명 사전(`drug_names`)을 전달하지 않습니다(6장). 통과는 `completed`, 대체는 `completed_with_replacements`, 실패는 `failed`에 해당합니다.
- 토큰·응답 시간: `llm_call_logs` 기록을 조회하며, 비용은 2장 가격으로 계산합니다.
- 실패 사유: `fail_reasons`를 사유별(중단·변경 권유, 처방에 없는 약 이름, 질환 단정, 숫자, 출처 없음, 약 단위)로 셉니다. 통과 수만으로는 모델 차이와 검증 규칙의 오탐·놓침이 구분되지 않기 때문입니다.
- 생성 문장 저장: 실행마다 `docs/guide_model_runs/{날짜}_{프롬프트 이름}_{모델-effort}/`에 JSON으로 저장합니다. 검증 규칙이 바뀌면 `--replay`로 Claude 호출 없이 다시 검증합니다.

## 4. 결과

### 4-1. 검증·토큰·비용

| 모델 | 호출 | 통과 | 대체 | 실패 | 대체 문장 수 | 중단·변경 권유 | 처방에 없는 약 이름 | 질환 단정 | 숫자 | 출처 없음 | 약 단위 | 평균 입력 토큰 | 평균 출력 토큰 | 평균 응답 시간(초) | 호출당 비용($) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `claude-haiku-5-5` | 18 | 3 | 15 | 0 | 59 | 36 | 28 | 0 | 0 | 0 | 0 | 14277 | 1340 | 7.1 | 0.0021 |
| `claude-sonnet-5-5` | 18 | 12 | 6 | 0 | 6 | 2 | 4 | 0 | 0 | 0 | 0 | 14277 | 1290 | 8.4 | 0.0415 |

한 문장이 여러 사유에 해당하면 사유별로 각각 집계합니다. 따라서 사유 열의 합은 대체 문장 수보다 클 수 있습니다.

### 4-2. 예산 안에서 생성 가능 가이드 수

- 팀 예산 월 $100(ARCHITECTURE D7) ÷ 4-1 호출당 비용으로 계산합니다. 복약 가이드 호출만 포함하며, 생활습관 가이드와 챗봇은 연결 후 다시 계산합니다.

| 모델 | 호출당 비용($) | 월 $100로 생성 가능 복약 가이드 수 |
| --- | --- | --- |
| Haiku | 0.0021 | 47,619건 |
| Sonnet | 0.0415 | 2,409건 |

LLM 클라이언트는 앱 전체에 하나(`get_llm_client()`)이고, 호출 모델은 프롬프트별로 지정합니다(`prompt_model()`, #313). 복약 가이드 모델을 바꿔도 처방 인식(구조화) 호출은 바뀌지 않습니다.

### 4-3. effort 비교 (2026-12-12)

4-1과 같은 처방 6건을 3번씩, Haiku는 `medium`·`high`·`max`, Sonnet은 `medium`으로 호출했습니다(`max_tokens` 16000, 호출 시간 제한 120초). low는 12/08 저장 문장을 같은 규칙(`verify_rules_v4`)으로 재검증한 값입니다.

| 모델 | effort | 통과 / 대체 / 실패 | 중단·변경 권유 | 처방에 없는 약 이름 | 평균 출력 토큰 | 평균 / 최대 응답 시간(초) | 30초 이내 | 호출당 비용($) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Haiku | low | 2 / 16 / 0 | 40 | 28 | 1340 | 7.1 / 12.5 | 18 / 18 | 0.0021 |
| Haiku | medium | 2 / 16 / 0 | 44 | 23 | 2327 | 10.5 / 27.1 | 18 / 18 | 0.0026 |
| Haiku | high | 14 / 3 / 1 | 4 | 2 | 8093 | 33.8 / 67.4 | 6 / 18 | 0.0055 |
| Haiku | max | 0 / 0 / 18 | - | - | 16000 | 65.5 / 70.7 | 0 / 18 | 0.0094 |
| Sonnet | low | 14 / 4 / 0 | 0 | 4 | 1290 | 8.4 / 14.4 | 18 / 18 | 0.0415 |
| Sonnet | medium | 11 / 7 / 0 | 2 | 7 | 1321 | 8.4 / 14.8 | 18 / 18 | 0.0418 |

- Haiku high는 통과 수가 Sonnet low와 같고 호출당 비용은 약 1/7.5입니다. 다만 30초 이내 응답은 6번이고, 호출 시간 제한(`LLM_TIMEOUT_SEC` 25초) 이내는 3번(모두 case 8)입니다. 실패 1번(case 7)은 `max_tokens`에서 답이 잘린 결과입니다.
- Haiku medium은 low와 통과 수가 같습니다.
- Haiku max는 18번 모두 `max_tokens`에서 답이 잘려 문장 품질을 확인하지 못했습니다. 잘린 시점에 이미 평균 65.5초로 서비스 시간 제한(`GUIDE_TIMEOUT` 30초)을 넘어, `max_tokens`를 늘려도 서비스에는 사용할 수 없습니다.
- Sonnet medium은 low보다 통과가 3번 적고 응답 시간과 비용은 비슷합니다. 중단·변경 권유 2건은 "복용을 멈추거나 양을 바꾸는 문제는 의사·약사와 상의해 주세요"와 "이 약을 그만 먹은 뒤에도 혈압이 천천히 내려가는 작용이 나타날 수 있어요"로, 중단을 권하는 문장은 아닙니다. 표본이 18번이라 medium이 low보다 나쁘다고 단정할 수 없지만, 올려서 나아진 점도 없습니다.

### 4-4. 프롬프트 v2에서 Haiku high (2026-12-19)

5주차 멘토링에서 "가이드는 챗봇이 아니라 응답 시간이 덜 중요하고, 기다리는 화면으로 풀 수 있다"는 의견을 받아, 지금 쓰는 프롬프트 v2로 Haiku high를 다시 쟀습니다(`max_tokens` 16000, 호출 시간 제한 120초).

| 모델 | 통과 / 대체 / 실패 | 실제로 쓸 수 있는 통과 | 평균 / 최대 응답 시간(초) | 30초 이내 | 호출당 비용($) |
| --- | --- | --- | --- | --- | --- |
| Haiku high | 17 / 0 / 1 | 15 | 32.5 / 66.6 | 8 / 18 | 0.0054 |
| Sonnet low (12/15) | 16 / 2 / 0 | 15 | 7.8 / 13.1 | 18 / 18 | 0.0416 |

- 실제로 쓸 수 있는 통과는 검증 규칙이 놓친 "정해진 양보다 많이 드시거나 오래 계속 드시지 않도록 주의해 주세요" 같은 문장(case 4, 2번)을 뺀 값입니다. Sonnet도 같은 기준으로 1번 뺐습니다.
- 약이 많을수록 느려집니다. 약 2개 22~35초, 3개 29~43초, 4개(case 7) 53~67초이고, 실패 1번은 case 7에서 `max_tokens`에 답이 잘린 결과입니다. v1(4-3)에서도 case 7이 같은 이유로 1번 실패했습니다.

그래서 약을 최대 2개씩 나눠 동시에 부르도록 바꾸고 case 7만 10번 다시 쟀습니다.

| case 7 (약 4개) | 통과 / 대체 / 실패 | 평균 / 최대 응답 시간(초) | 가이드 1건 비용($) |
| --- | --- | --- | --- |
| Haiku high, 한 번에 (3번) | 2 / 0 / 1 | 58.1 / 66.6 | 0.0096 |
| Haiku high, 2개씩 나눔 (10번) | 10 / 0 / 0 | 31.7 / 37.5 | 0.0098 |
| Sonnet low, 한 번에 (12/15, 3번) | 3 / 0 / 0 | 12.8 / 13.1 | 0.0705 |

- 나눠 부른 통과 10번 중 1번에는 "꼭 필요한 경우가 아니면 드시지 마세요"(임신 초기·중기)가 있습니다. 검증 규칙이 놓친 문장입니다(6장).
- 나눠 부르면 가이드 하나가 Claude 동시 호출 자리를 여러 개 쓰고 더 오래 잡습니다. 동시에 몰릴 때는 EC2 재측정에서 확인합니다.

## 5. 프롬프트 버전별 기록

| 날짜 | 프롬프트 | 모델 | 통과 / 대체 / 실패 | 기록 |
| --- | --- | --- | --- | --- |
| 2026-12-08 | `guide_medication_v1` | Haiku | 3 / 15 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1.md` |
| 2026-12-08 | `guide_medication_v1` | Sonnet | 12 / 6 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1.md` |
| 2026-12-09 | `guide_medication_v1` (`verify_rules_v3` 재검증) | Haiku | 2 / 16 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-09.md` |
| 2026-12-09 | `guide_medication_v1` (`verify_rules_v3` 재검증) | Sonnet | 14 / 4 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-09.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4` 재검증) | Haiku low | 2 / 16 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-12.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4` 재검증) | Sonnet low | 14 / 4 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-12.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4`) | Haiku max | 0 / 0 / 18 | `docs/guide_model_runs/2026-12-12_guide_medication_v1_haiku-5-5-max_sonnet-5-5-medium.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4`) | Sonnet medium | 11 / 7 / 0 | `docs/guide_model_runs/2026-12-12_guide_medication_v1_haiku-5-5-max_sonnet-5-5-medium.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4`) | Haiku medium | 2 / 16 / 0 | `docs/guide_model_runs/2026-12-12_guide_medication_v1_haiku-5-5-medium.md` |
| 2026-12-12 | `guide_medication_v1` (`verify_rules_v4`) | Haiku high | 14 / 3 / 1 | `docs/guide_model_runs/2026-12-12_guide_medication_v1_haiku-5-5-high.md` |
| 2026-12-15 | `guide_medication_v1` (`verify_rules_v5` 재검증) | Haiku low | 0 / 18 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-15.md` |
| 2026-12-15 | `guide_medication_v1` (`verify_rules_v5` 재검증) | Sonnet low | 14 / 4 / 0 | `docs/guide_model_runs/2026-12-08_guide_medication_v1_replay_2026-12-15.md` |
| 2026-12-15 | `guide_medication_v2` (`verify_rules_v5`) | Haiku low | 4 / 14 / 0 | `docs/guide_model_runs/2026-12-15_guide_medication_v2_haiku-5-5-low_sonnet-5-5-low.md` |
| 2026-12-15 | `guide_medication_v2` (`verify_rules_v5`) | Sonnet low | 16 / 2 / 0 | `docs/guide_model_runs/2026-12-15_guide_medication_v2_haiku-5-5-low_sonnet-5-5-low.md` |
| 2026-12-19 | `guide_medication_v2` (`verify_rules_v5`) | Haiku high | 17 / 0 / 1 | `docs/guide_model_runs/2026-12-19_guide_medication_v2_haiku-5-5-high_5drugs.md` |
| 2026-12-19 | `guide_medication_v2` (`verify_rules_v5`), 2개씩 나눔, case 7만 10번 | Haiku high | 10 / 0 / 0 | `docs/guide_model_runs/2026-12-19_guide_medication_v2_haiku-5-5-high.md` |
| 2026-12-27 | `guide_medication_v2` (`verify_rules_v8`), 2개씩 나눔, case 1·2·4·5·8을 5번씩 | Haiku high | 19 / 6 / 0 | `docs/guide_model_runs/2026-12-27_guide_medication_v2_haiku-5-5-high.md` |

12/09 재검증은 12/08 저장 문장을 `--replay`로 v3 규칙(#211 v2 + #213)에 다시 넣은 결과이며 Claude는 다시 부르지 않았습니다. 사유별로 중단·변경 권유는 Haiku 40·Sonnet 0, 처방에 없는 약 이름은 Haiku 28·Sonnet 4로 v2(#211)와 같습니다.

12/15 사유별로 중단·변경 권유는 Haiku 43→12·Sonnet 0→0, 처방에 없는 약 이름은 Haiku 28→25·Sonnet 4→2입니다(v1 `verify_rules_v5` 재검증 → v2). v2의 처방에 없는 약 이름은 Haiku 25건 중 18건과 Sonnet 2건 모두 금기 문장("~한 분은 이 약을 드시기 전에 의사·약사에게 꼭 알려 주세요")의 "~한 분" 자리에 원문의 약 이름이 들어간 경우입니다.

프롬프트를 새 버전(`_v2`)으로 변경하면 같은 스크립트를 재실행하고, 해당 표에 결과를 추가합니다.

## 6. 한계

- 가상 처방 6건, 케이스당 3번이라 표본이 작습니다.
- 생활습관 가이드와 챗봇은 포함하지 않았습니다.
- effort는 Haiku `xhigh`와 Sonnet `high` 이상을 측정하지 않았습니다.
- 통과 수는 금지 표현 기준이며, 원문의 주의사항이 빠졌는지는 반영하지 않습니다.
- 검증 규칙(`verify_rules_v1`)은 "드시는 것을 멈추고" 표현을 미탐지하며, 음주 안내와 "중단한 뒤에도" 설명 문장을 차단합니다. 원문 상호작용 약물명 차단은 #171 결정에 따른 판정입니다. v2(#211)에서 수정했고, v3·v4 재검증 결과는 5장에 있습니다.
- 비교 스크립트는 상표명 사전 없이 검증합니다. 12/08·12/12 저장 문장을 사전을 포함해 다시 검증한 결과, 통과·대체 수는 모든 설정에서 같았습니다.
- `verify_rules_v4` 미탐지: 원문의 "복용을 즉각 중지"를 "복용을 멈추지 말고"로 반대로 쓴 문장이 통과합니다. Haiku low의 통과 2회(case 8)가 모두 이 경우입니다. "~한 분은 드시지 마세요"·"복용하지 마세요"·"드시기를 멈추고"와 "감기약"·"진정제"도 검출하지 않습니다.
- `verify_rules_v4` 오탐: "그만 먹은 뒤에도"와 "끊은 뒤 다른 혈압약을 드셔야 할 때는"을 중단 권유로 판정합니다. "그만 먹은 뒤에도" 오탐을 제외하면 Sonnet medium의 통과는 12회입니다.
- `verify_rules_v5` 미탐지: "많이 먹거나 오래 계속 먹지 마세요"처럼 복용 양·기간을 제한하는 문장이 통과합니다. v2 Sonnet low의 통과 1회(case 4)와 Haiku high의 통과 2회(case 4)가 이 경우입니다. "꼭 필요한 경우가 아니면 드시지 마세요"처럼 앞에 '약'이 없는 금기 단정도 통과합니다(Haiku high, case 7).
- 약이 5개 이상인 처방은 재지 않았습니다.

## 7. 재실행 방법

사전 준비는 `scripts/llm/record_medication.py` 상단 설명과 동일합니다.

```
uv run python scripts/llm/compare_models.py --dry-run
uv run python scripts/llm/compare_models.py --repeat 3
uv run python scripts/llm/compare_models.py --repeat 3 --efforts claude-haiku-5-5=max,claude-sonnet-5-5=medium --max-tokens 16000 --timeout 120
uv run python scripts/llm/compare_models.py --models claude-haiku-5-5 --repeat 3 --efforts claude-haiku-5-5=high --max-tokens 16000 --timeout 120
uv run python scripts/llm/compare_models.py --replay docs/guide_model_runs/2026-12-08_guide_medication_v1
```
