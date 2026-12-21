/** 서비스 워커(public/sw.js) 등록. 개발 서버에서는 화면 갱신과 섞이지 않게 등록하지 않습니다 (REQ-NFR-019) */
export function registerServiceWorker() {
  if (!import.meta.env.PROD || !("serviceWorker" in navigator)) return;
  window.addEventListener("load", () => {
    // updateViaCache: 브라우저 캐시를 거치지 않고 sw.js 새 버전을 바로 확인 (웹 푸시를 더할 때도 바로 반영)
    navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).catch(() => {
      // 등록하지 못해도 화면은 그대로 쓸 수 있습니다
    });
  });
}
