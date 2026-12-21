// 서비스 워커 (REQ-NFR-019, REQ-NOTI-002). 인터넷이 끊겼을 때 안내 화면(offline.html)을 보여 주고, 복약 웹 푸시를 알림으로 띄웁니다.
// 화면 파일·API 응답·푸시 내용은 저장하지 않습니다. 새 배포 뒤 옛 화면이 남거나, 같은 기기에 처방 정보가 남지 않게 하려는 것입니다.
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

// ---- 복약 웹 푸시 (REQ-NOTI-002, 명세 7-G). 본문은 서버가 보낸 JSON {title, body, url} ----
// 잠금 화면에 보이므로 서버가 약 이름을 넣지 않습니다. 여기서도 본문을 그대로 쓰기만 합니다.
const DEFAULT_PUSH = { title: "다올", body: "약 드실 시간이에요", url: "/" };

// 같은 사이트 안 주소만 열어 줍니다. 그 밖의 값이 오면 홈으로
function safeUrl(url) {
  try {
    const parsed = new URL(url, self.location.origin);
    return parsed.origin === self.location.origin ? parsed.pathname + parsed.search : "/";
  } catch {
    return "/";
  }
}

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    // JSON이 아니면 기본 문구로 띄웁니다. 푸시를 받고 알림을 안 띄우면 브라우저가 구독을 끊을 수 있어서 꼭 띄웁니다
  }
  event.waitUntil(
    self.registration.showNotification(data.title || DEFAULT_PUSH.title, {
      body: data.body || DEFAULT_PUSH.body,
      icon: "/icons/icon-192.png",
      tag: "dose", // 쌓이지 않고 가장 최근 알림 하나만 남게
      renotify: true, // 같은 tag로 바뀔 때도 다시 울리게
      data: { url: safeUrl(data.url || DEFAULT_PUSH.url) },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = safeUrl((event.notification.data && event.notification.data.url) || DEFAULT_PUSH.url);
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (windows) => {
      const open = windows.find((w) => new URL(w.url).origin === self.location.origin);
      if (!open) return self.clients.openWindow(target);
      try {
        await open.focus();
        return await open.navigate(target); // 열려 있던 앱을 그 회차 주소로 (다시 불러오며 홈이 해당 칸을 엶)
      } catch {
        return self.clients.openWindow(target); // navigate를 지원하지 않는 브라우저는 새 창으로
      }
    }),
  );
});
