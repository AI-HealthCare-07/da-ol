// 꽃 종류별 모양·색 (REQ-MED-023, 명세 7-H flower_types.code). 화단 날짜 칸·홈 3D 약통 꽃·상점 그림이 같은 색을 씁니다.
// 상점 그림 파일(public/flowers/*.svg)도 이 색으로 그렸습니다. 모르는 code·null(기본 꽃)은 데이지입니다.
export type PetalShape = "round" | "cup" | "pointed";

export interface FlowerLook {
  petal: string; // 꽃잎 색
  center: string; // 가운데 색
  petals: number; // 꽃잎 수 (cup은 쓰지 않음)
  shape: PetalShape;
}

const DAISY: FlowerLook = { petal: "#f9b4c4", center: "#ffd36e", petals: 5, shape: "round" };

export const FLOWER_LOOKS: Record<string, FlowerLook> = {
  daisy: DAISY,
  tulip: { petal: "#ef6f6c", center: "#ef6f6c", petals: 3, shape: "cup" },
  sunflower: { petal: "#ffc83d", center: "#8a5a2b", petals: 10, shape: "round" },
  poinsettia: { petal: "#d9363e", center: "#ffd36e", petals: 6, shape: "pointed" },
};

export function flowerLook(code: string | null | undefined): FlowerLook {
  return (code && FLOWER_LOOKS[code]) || DAISY;
}

const flowers: Record<string, { image: string; name: string }> = {
  daisy: { image: "daisy", name: "데이지" },
  tulip: { image: "tulip", name: "튤립" },
  sunflower: { image: "sunflower", name: "해바라기" },
  poinsettia: { image: "poinsettia", name: "포인세티아" },
  pine_bonsai: { image: "bonsai", name: "소나무 분재" },
  orchid: { image: "orchid-bare", name: "난초" },
};

// 화단에서 null은 기본 꽃이다. 새 상품 코드는 지원하기 전까지 종류를 추정하지 않는다.
export function flowerFront(code: string | null) {
  const key = code ?? "daisy";
  return Object.hasOwn(flowers, key) ? flowers[key] : undefined;
}
