// 약 표시 규칙 (여러 화면 공용)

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
