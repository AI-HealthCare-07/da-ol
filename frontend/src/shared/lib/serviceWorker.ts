/** 서비스 워커(public/sw.js) 등록. 개발 서버에서는 화면 갱신과 섞이지 않게 등록하지 않습니다 (REQ-NFR-019) */
export function registerServiceWorker() {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // 등록하지 못해도 화면은 그대로 쓸 수 있습니다
    });
  });
}
