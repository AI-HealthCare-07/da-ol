// 서비스 워커 (REQ-NFR-019). 인터넷이 끊겼을 때 안내 화면(offline.html)만 보여 줍니다.
// 화면 파일·API 응답은 저장하지 않습니다. 새 배포 뒤 옛 화면이 남거나, 같은 기기에 처방 정보가 남지 않게 하려는 것입니다.
const CACHE = "daol-offline-v1"; // offline.html을 고치면 숫자를 올립니다
const OFFLINE_URL = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.add(new Request(OFFLINE_URL, { cache: "reload" })))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return; // 화면 열기만 봅니다. API·이미지는 브라우저가 그대로 처리
  event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE_URL)));
});
