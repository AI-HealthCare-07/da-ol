import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { disablePush, enablePush, getPushState, type PushState } from "@/shared/lib/webPush";
import PartnerSection from "./PartnerSection";
import "./NotificationSettingsPage.css";

// E-3 알림 설정 (2차, REQ-NOTI-002, 명세 7-G). 이 기기의 복약 웹 푸시를 켜고 끕니다.
// 켜져 있는지는 서버가 아니라 브라우저 구독으로 봅니다. 허용 창은 [알림 켜기]를 누를 때만 뜹니다.
// 아래에 파트너 알림 칸(NOTI-006, PartnerSection)이 있습니다. 재알림·알림 센터는 3차.

const PRIMARY = "tap w-full rounded-2xl olive-action py-4 text-lg font-bold";
const SECONDARY = "tap w-full rounded-2xl border border-line bg-white py-4 text-lg font-bold text-ink shadow-card hover:bg-surface-muted disabled:text-ink-sub";

function Notice({ title, children, enabled = false }: { title: string; children: ReactNode; enabled?: boolean }) {
  return (
    <section className="device-notice rounded-3xl bg-white shadow-card" role="status">
      <div className="notice-heading flex flex-col items-center gap-2 rounded-t-3xl bg-olive-soft px-4 py-6 text-olive-ink">
        <span className={`grid size-16 place-items-center rounded-full ${enabled ? "bg-olive text-white" : "bg-white"}`}>
          <svg aria-hidden="true" viewBox="0 0 24 24" className="size-8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M6 9a6 6 0 0 1 12 0q0 5 2 7v1H4v-1q2-2 2-7M10 20q2 2 4 0" />
            {enabled && <path d="M2 9q0-4 3-7m17 7q0-4-3-7" />}
          </svg>
        </span>
        <h2
          tabIndex={-1}
          className="scroll-mt-16 rounded-md text-center text-xl font-extrabold text-balance break-keep focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-olive"
        >
          {title}
        </h2>
      </div>
      <div className="notice-body space-y-4 p-4 text-center leading-7 text-pretty break-keep">{children}</div>
    </section>
  );
}

export default function NotificationSettingsPage() {
  const [state, setState] = useState<PushState | "failed" | null>(null);
  const [busy, setBusy] = useState(false);
  const [needsPermission, setNeedsPermission] = useState(false);
  const [permissionDismissed, setPermissionDismissed] = useState(false);
  const [failedAction, setFailedAction] = useState<"on" | "off">();
  const [subscriptionIssue, setSubscriptionIssue] = useState<"registration" | "removal">();
  const actionGroup = useRef<HTMLDivElement>(null);
  const settings = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef(false);
  const revision = useRef(0);
  const changing = useRef(false);

  // 설정에서 돌아오거나 구독이 바뀐 뒤에는 앞서 시작한 조회 결과를 무시한다.
  const refresh = useCallback((target?: "on" | "off", failed = false) => {
    const request = ++revision.current;
    return getPushState()
      .catch(() => "failed" as const)
      .then((current) => {
        if (request !== revision.current) return;
        setState(current);
        const shouldAsk = current === "off" && window.Notification?.permission === "default";
        setNeedsPermission(shouldAsk);
        if (!shouldAsk) setPermissionDismissed(false);
        // 해제 요청이 예외 없이 끝나도 구독이 남을 수 있어 실제 상태를 확인합니다.
        if (current === "off") setSubscriptionIssue(undefined);
        else if (target === "off") setSubscriptionIssue("removal");
        else if (target === "on") setSubscriptionIssue(failed ? "registration" : undefined);
        setFailedAction(failed ? target : undefined);
      });
  }, []);

  useEffect(() => {
    const resume = () => {
      if (!document.hidden && !changing.current) void refresh();
    };
    void refresh();
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    return () => {
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
    };
  }, [refresh]);

  const showFailure = (state === "off" && !!failedAction) || (state === "on" && !!subscriptionIssue);
  useLayoutEffect(() => {
    if (busy || !restoreFocus.current) return;
    restoreFocus.current = false;
    // 기다리는 동안 다른 곳으로 이동했다면 그 위치를 유지합니다.
    const button = actionGroup.current?.querySelector("button") ?? settings.current?.querySelector(".device-notice button");
    if (document.activeElement !== document.body && document.activeElement !== button) return;
    const target = button ?? settings.current?.querySelector<HTMLElement>(".device-notice h2");
    target?.focus({ preventScroll: true });
    (actionGroup.current ?? target)?.scrollIntoView({ block: "nearest" });
  }, [busy, state, permissionDismissed]);

  const run = async (target?: "on" | "off") => {
    if (changing.current) return;
    changing.current = true;
    restoreFocus.current = true;
    revision.current++;
    setBusy(true);
    setPermissionDismissed(false);
    let failed = false;
    try {
      if (target === "on") setPermissionDismissed((await enablePush()) === "off");
      if (target === "off") await disablePush();
    } catch {
      failed = true;
    }
    await refresh(target, failed);
    changing.current = false;
    setBusy(false);
  };

  return (
    <div ref={settings} className="space-y-3 px-4 pt-2 pb-6">
      <h2 className="text-xl font-bold">이 기기 알림</h2>
      {state === null && <p role="status" className="py-6 text-center text-ink-sub">알림 상태를 확인하고 있어요…</p>}
      {state === "failed" && (
        <Notice title={busy ? "알림 상태를 확인하는 중이에요" : "알림 상태를 확인하지 못했어요"}>
          <p>{busy ? "잠시만 기다려 주세요." : "잠시 후 다시 확인해 주세요."}</p>
          <button
            type="button"
            className="tap min-w-[calc(6em+3rem)] scroll-mt-16 scroll-mb-[calc(var(--tabs-height,0px)+0.75rem)] rounded-2xl olive-action px-6 font-bold"
            disabled={busy}
            onClick={() => void run()}
          >
            {busy ? "확인 중…" : "다시 확인하기"}
          </button>
        </Notice>
      )}
      {state === "on" && !subscriptionIssue && (
        <Notice title="알림이 켜져 있어요" enabled>
          <p>복용 시간이 되면 이 기기로 알려 드려요.</p>
          <p className="rounded-2xl bg-leaf-soft px-4 py-2 text-olive-ink">잠금 화면에 보여도 괜찮게, 약 이름은 알림에 넣지 않아요.</p>
        </Notice>
      )}
      {state === "off" && (
        <Notice title="알림이 꺼져 있어요">
          <p>켜면 복용 시간이 되었을 때 이 기기로 알려 드려요.</p>
          {needsPermission && (
            <p className="rounded-2xl bg-cream px-4 py-2 text-ink-sub">
              {permissionDismissed ? "알림 설정은 바뀌지 않았어요." : "알림 허용 창이 뜨면 [허용]을 눌러 주세요."}
            </p>
          )}
        </Notice>
      )}
      {state === "denied" && (
        <Notice title="알림이 꺼져 있어요">
          <p>이 기기에서 다올의 알림을 막아 둔 상태예요.</p>
          <p className="rounded-2xl bg-whitegold-light px-4 py-2 font-semibold text-sun-ink">브라우저(또는 휴대폰) 설정에서 다올의 알림을 허용한 뒤 이 화면으로 돌아와 주세요.</p>
        </Notice>
      )}
      {state === "needs-install" && (
        <Notice title="홈 화면에 추가하면 켤 수 있어요">
          <p>아이폰은 홈 화면에 추가한 다올 앱에서만 알림을 켤 수 있어요.</p>
          <ol className="list-decimal space-y-2 rounded-2xl bg-cream py-4 pr-4 pl-10 text-left marker:font-bold marker:text-olive">
            <li>사파리 아래의 공유 버튼을 눌러요.</li>
            <li>[홈 화면에 추가]를 눌러요.</li>
            <li>홈 화면에 생긴 다올 앱을 열고, 이 화면에서 [알림 켜기]를 눌러요.</li>
          </ol>
        </Notice>
      )}
      {state === "unsupported" && (
        <Notice title="이 브라우저에서는 알림을 켤 수 없어요">
          <p>크롬에서 다올을 열어 주세요.</p>
        </Notice>
      )}
      {state === "unavailable" && (
        <Notice title="알림을 준비하고 있어요">
          <p>아직 알림을 켤 수 없어요. 잠시 후 다시 확인해 주세요.</p>
        </Notice>
      )}

      {(state === "off" || state === "on") && (
        <div
          ref={actionGroup}
          className={`flex flex-col gap-6 scroll-mb-[calc(var(--tabs-height,0px)+0.75rem)] ${permissionDismissed ? "scroll-mt-40" : "scroll-mt-16"} ${showFailure ? "notification-recovery" : ""}`}
        >
          {state === "on" && subscriptionIssue === "removal" && (
            <Notice title="이 기기에서 알림을 끄지 못했어요">
              <p role="alert" className="rounded-2xl bg-whitegold-light px-4 py-2 font-semibold text-sun-ink">
                아래의 ‘알림 끄기’를 다시 눌러 주세요.
              </p>
            </Notice>
          )}
          {state === "on" && subscriptionIssue === "registration" && (
            <Notice title="알림 등록을 확인할 수 없어요">
              <p>이 기기로 복약 알림이 오지 않을 수 있어요.</p>
              <p className="rounded-2xl bg-whitegold-light px-4 py-2 font-semibold text-sun-ink">
                아래에서 알림을 끈 뒤 다시 켜 주세요.
              </p>
            </Notice>
          )}
          {state === "off" && (
            <button type="button" className={PRIMARY} disabled={busy} onClick={() => void run("on")}>
              {busy ? "켜는 중…" : "알림 켜기"}
            </button>
          )}
          {state === "on" && (
            <button type="button" className={SECONDARY} disabled={busy} onClick={() => void run("off")}>
              {busy ? "끄는 중…" : "알림 끄기"}
            </button>
          )}
          {/* 서버 삭제 요청이 실패해도 브라우저 구독은 해제될 수 있다. */}
          {failedAction === "off" && state === "off" && (
            <p role="alert" className="rounded-2xl bg-whitegold-light p-4 text-center leading-7 break-keep text-sun-ink">
              이 기기 알림은 꺼졌어요. 다올에 변경 사항이 저장됐는지는 확인하지 못했어요.
            </p>
          )}
          {failedAction === "on" && state === "off" && (
            <p role="alert" className="rounded-2xl bg-error-soft p-4 text-center leading-7 break-keep text-error">
              알림을 켜지 못했어요. 다시 시도해 주세요
            </p>
          )}
        </div>
      )}
      <PartnerSection />
    </div>
  );
}
