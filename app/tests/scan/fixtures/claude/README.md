# Claude 응답 fixture (#102)

`app/tests/scan/test_structurer_saved.py`에서 씁니다. CI는 Claude를 부르지 않고 이 응답만 재사용합니다.

| 파일 | 입력 |
| --- | --- |
| `caseNN.json` | `../clova/real/caseNN.json`(테스트 처방 = 가상 데이터)을 `mask_lines()`로 가린 줄 |

각 파일에는 `case`, `doc_type`, `prompt`(프롬프트 버전), `model`, `text`(Claude 응답 글자)만 둡니다. 요청 본문은 저장하지 않습니다.

만드는 방법 (키가 필요해서 사람이 실행):

```bash
uv run python scripts/llm/register_prompts.py
uv run python scripts/llm/record_structurer.py
```

- 프롬프트(`app/core/llm/prompts/`)를 바꾸면 다시 받습니다.
- 테스트 처방은 모두 가상 데이터라 저장해도 됩니다. **실제 처방전 응답은 절대 저장하지 않습니다.**
