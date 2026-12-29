"""Claude 호출 공용 모듈 (#102). 처방 인식·가이드·챗봇이 같이 씁니다.

- prompts.py: 프롬프트 파일과 prompt_versions 등록·조회
- client.py: AsyncAnthropic 감싸기, 동시 호출 제한, llm_call_logs 기록
"""
