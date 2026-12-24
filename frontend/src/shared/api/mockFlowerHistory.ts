// 화단과 통계가 함께 쓰는 시연용 개화 기록
type DayState = "flower" | "soil" | "empty";

export const TODAY = "2026-11-20";
export const THIS_MONTH = TODAY.slice(0, 7);
const SAME_AS_HOME: Record<string, DayState> = {
  "2026-11-14": "empty",
  "2026-11-15": "empty",
  "2026-11-16": "soil",
  "2026-11-17": "flower",
  "2026-11-18": "soil",
  "2026-11-19": "flower",
};
export const TAKEN: Record<DayState, number> = { flower: 8, soil: 6, empty: 0 }; // 하루 8번 중 먹은 횟수
export const JOINED_MONTH = "2026-09";
const JOINED_DAY = 15; // 가입한 날 앞은 예정이 없어 빈 칸

export function stateOf(date: string): DayState {
  if (date < JOINED_MONTH || date >= TODAY) return "empty";
  const [, month, day] = date.split("-").map(Number);
  if (date.startsWith(JOINED_MONTH) && day < JOINED_DAY) return "empty";
  return SAME_AS_HOME[date] ?? ((day * 7 + month) % 5 === 0 ? "soil" : "flower");
}

// 꽃 종류: 11월 1~10일은 튤립, 그 밖은 기본 꽃(데이지). 상점에서 고른 꽃이 화단에 어떻게 보이는지 확인용 (MED-023)
export function flowerCodeOf(date: string): string | null {
  return date >= "2026-11-01" && date <= "2026-11-10" ? "tulip" : null;
}
