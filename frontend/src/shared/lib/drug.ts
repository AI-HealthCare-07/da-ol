// 약 표시 규칙 (여러 화면 공용)
import { monthDay, routineTodayKST } from "./date";

/**
 * 성분명을 상품명 옆에 따로 보여 줄지 정합니다. 보여 줄 성분명을 돌려주고, 숨길 때는 null.
 * 공공데이터 상품명에 이미 "(성분명)"이 붙은 약이 많아서(예: "우루사정100밀리그램(우르소데옥시콜산)")
 * 그대로 붙이면 성분명이 두 번 나옵니다. 띄어쓰기만 다른 경우도 같은 것으로 봄
 */
export function extraIngredient(drugName: string, ingredient: string | null): string | null {
  if (!ingredient) return null; // 공공데이터에 없는 약
  const squash = (s: string) => s.replace(/\s/g, "");
  return squash(drugName).includes(squash(ingredient)) ? null : ingredient;
}

/**
 * 남은 기간 문구 (C-1 약 카드, C-2 내 복용 정보).
 * 시작 전인 약은 서버가 remaining_days에 총 일수를 보내서(명세 5-0) "7일 남음"으로 보이므로 시작일로 표시합니다.
 * today는 서버 remaining_days와 같은 오늘(회원 일과 기준, 화면은 useRoutineToday() 값)이고, 넘기지 않으면 기본 일과(00:00~03:00은 어제)로 계산합니다.
 * 날짜는 "YYYY-MM-DD"라 문자열 비교로 앞뒤를 정합니다
 */
export function remainingLabel(startDate: string, remainingDays: number, today = routineTodayKST()): string {
  if (startDate > today) return `${monthDay(startDate)}부터`;
  return remainingDays > 0 ? `${remainingDays}일 남음` : "복용 끝";
}
