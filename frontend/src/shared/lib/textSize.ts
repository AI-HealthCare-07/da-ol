// 글자 크게 보기 (REQ-NFR-009, 와이어프레임 E-4). 이 기기에만 저장하고 서버에는 보내지 않습니다.
// 켜면 <html data-text-size="large">가 붙고, index.css가 글자 크기만 1.25배(본문 16 → 20px)로 키웁니다.

const KEY = "daol.textSize";

export function isLargeText(): boolean {
  try {
    return localStorage.getItem(KEY) === "large";
  } catch {
    return false; // 저장소를 못 쓰는 브라우저는 기본 크기
  }
}

function apply(large: boolean) {
  if (large) document.documentElement.dataset.textSize = "large";
  else delete document.documentElement.dataset.textSize;
}

export function setLargeText(large: boolean) {
  apply(large);
  try {
    if (large) localStorage.setItem(KEY, "large");
    else localStorage.removeItem(KEY);
  } catch {
    // 저장하지 못해도 지금 화면에는 적용됨
  }
}

// 앱 시작 때 화면을 그리기 전에 부릅니다(작은 글씨로 그렸다가 커지는 깜빡임 방지).
export function applySavedTextSize() {
  apply(isLargeText());
}
