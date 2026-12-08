// guide.ts와 mock.ts가 같이 쓰는 값. guide.ts가 mock.ts를 가져오므로, 서로 가져오다 초기화가 꼬이지 않게 따로 둡니다.

/**
 * 검증에 걸렸는데 바꿀 공공데이터 원문이 없을 때 서버가 넣는 고정 문구
 * (app/services/medication_guide.py FALLBACK_TEXT, 명세 7-1 비고 표).
 * '확인이 필요해요' 표시와 같은 문장이라 본문에서는 숨깁니다.
 */
export const FALLBACK_FIXED_TEXT = "이 부분은 의사·약사에게 확인해 주세요";
