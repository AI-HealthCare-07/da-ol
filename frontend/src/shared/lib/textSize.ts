// 글자 크게 보기 (REQ-NFR-009, 와이어프레임 E-4). 이 기기에만 저장하고 서버에는 보내지 않습니다.
// 켜면 <html data-text-size="large">가 붙고, index.css가 글자 크기만 1.25배(본문 16 → 20px)로 키웁니다.

const KEY = "daol.textSize";
const listeners = new Set<() => void>();
let snapshot = { large: false, saveFailed: false };

export function subscribeTextSize(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function getTextSizeSnapshot() {
  return snapshot;
}

function readSavedTextSize(): boolean {
  try {
    return localStorage.getItem(KEY) === "large";
  } catch {
    return false; // 저장소를 못 쓰는 브라우저는 기본 크기
  }
}

function apply(large: boolean, saveFailed = false) {
  if (large) document.documentElement.dataset.textSize = "large";
  else delete document.documentElement.dataset.textSize;
  snapshot = { large, saveFailed };
  listeners.forEach((listener) => listener());
}

export function setLargeText(large: boolean) {
  try {
    if (large) localStorage.setItem(KEY, "large");
    else localStorage.removeItem(KEY);
  } catch {
    // 같은 탭에서 설정 화면을 다시 열어도 적용된 크기와 저장 실패 안내를 유지합니다.
    apply(large, true);
    return;
  }
  apply(large);
}

// 다른 탭의 변경은 화면 설정을 열지 않은 동안에도 반영합니다.
function syncTextSize(event: StorageEvent) {
  if (event.key !== KEY && event.key !== null) return;
  if (event.storageArea === window.localStorage) apply(readSavedTextSize());
}

// 앱 시작 때 화면을 그리기 전에 부릅니다(작은 글씨로 그렸다가 커지는 깜빡임 방지).
export function applySavedTextSize() {
  window.addEventListener("storage", syncTextSize);
  apply(readSavedTextSize());
}
