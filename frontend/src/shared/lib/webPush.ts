import { deletePushSubscription, savePushSubscription } from "@/shared/api/pushSubscriptions";
import { USE_MOCK, VAPID_PUBLIC_KEY } from "@/shared/config/env";

// 복약 웹 푸시 켜기·끄기 (REQ-NOTI-002, 명세 7-G). 켜져 있는지는 서버에 묻지 않고 브라우저 구독(getSubscription)으로 봅니다.
// 허용 창은 enablePush()를 부를 때만 뜹니다(아이폰은 버튼을 눌러야 창이 뜸). 화면 문구는 호출하는 쪽에서 정합니다.

export type PushState =
  | "needs-install" // 아이폰: 홈 화면에 추가한 앱에서만 켤 수 있음
  | "unsupported" // 이 브라우저는 웹 푸시를 못 씀
  | "unavailable" // 공개키가 없음(배포 설정 전)
  | "denied" // 브라우저에서 알림을 막아 둠
  | "off"
  | "on";

const isIos = () =>
  /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
const supportsPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

// 가짜 모드(VITE_USE_MOCK)는 서버·브라우저 구독 없이 켜고 끄는 모양만 보여 줍니다
let mockOn = false;

export async function getPushState(): Promise<PushState> {
  if (USE_MOCK) return mockOn ? "on" : "off";
  if (isIos() && !isStandalone()) return "needs-install"; // 사파리 탭에는 PushManager가 없어서 지원 여부보다 먼저 봄
  if (!supportsPush()) return "unsupported";
  if (!VAPID_PUBLIC_KEY) return "unavailable";
  if (Notification.permission === "denied") return "denied";
  const registration = await navigator.serviceWorker.getRegistration();
  const subscription = await registration?.pushManager.getSubscription();
  return subscription && Notification.permission === "granted" ? "on" : "off";
}

// 공개키(base64url)를 subscribe가 받는 바이트로
function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const base64 = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

// 서비스 워커는 운영 빌드에서만 등록됩니다(shared/lib/serviceWorker.ts). 개발 서버에서는 없어서 켤 수 없음
async function readyRegistration(): Promise<ServiceWorkerRegistration> {
  const registration = await navigator.serviceWorker.getRegistration();
  if (!registration) throw new Error("service worker not registered");
  return registration.active ? registration : navigator.serviceWorker.ready;
}

/** 알림 켜기. 허용 창을 띄우고, 구독을 만들어 서버에 저장합니다. 허용하지 않으면 "denied"(막음) 또는 "off"(창을 닫음). 실패하면 던집니다 */
export async function enablePush(): Promise<PushState> {
  if (USE_MOCK) {
    mockOn = true;
    return "on";
  }
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return permission === "denied" ? "denied" : "off";

  const registration = await readyRegistration();
  const subscription =
    (await registration.pushManager.getSubscription()) ??
    (await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(VAPID_PUBLIC_KEY) }));
  const { endpoint, keys } = subscription.toJSON();
  try {
    if (!endpoint || !keys?.p256dh || !keys.auth) throw new Error("incomplete subscription");
    await savePushSubscription({ endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } });
  } catch (e) {
    await subscription.unsubscribe(); // 서버에 없는데 켜진 것처럼 보이지 않게 되돌림
    throw e;
  }
  return "on";
}

/** 알림 끄기. 서버 삭제가 실패해도 브라우저 구독은 끊습니다(서버에 남은 행은 푸시 서버가 404·410을 주면 지워짐) */
export async function disablePush(): Promise<PushState> {
  if (USE_MOCK) {
    mockOn = false;
    return "off";
  }
  const registration = await navigator.serviceWorker.getRegistration();
  const subscription = await registration?.pushManager.getSubscription();
  if (subscription) {
    try {
      await deletePushSubscription(subscription.endpoint);
    } finally {
      await subscription.unsubscribe();
    }
  }
  return "off";
}

/** 로그아웃 때 이 기기의 구독을 지웁니다. 다음에 이 기기로 로그인한 다른 회원에게 알림이 가지 않게 하려는 것이라, 실패해도 로그아웃은 진행합니다 */
export async function removeDeviceSubscription(): Promise<void> {
  if (USE_MOCK || !supportsPush()) return;
  try {
    await disablePush();
  } catch {
    /* 서버 삭제 실패·권한 없음 등은 로그아웃을 막지 않음 */
  }
}
