import { useCallback, useEffect, useState, type ReactNode } from "react";
import { disablePush, enablePush, getPushState, type PushState } from "@/shared/lib/webPush";
import PartnerSection from "./PartnerSection";

// E-3 알림 설정 (2차, REQ-NOTI-002, 명세 7-G). 이 기기의 복약 웹 푸시를 켜고 끕니다.
// 켜져 있는지는 서버가 아니라 브라우저 구독으로 봅니다. 허용 창은 [알림 켜기]를 누를 때만 뜹니다.
// 아래에 파트너 알림 칸(NOTI-006, PartnerSection)이 있습니다. 재알림·알림 센터는 3차.

const CARD = "rounded-2xl bg-white p-5 shadow-sm";
const PRIMARY = "tap w-full rounded-2xl bg-leaf py-4 text-lg font-bold text-white disabled:bg-[#cfd8c8]";
const SECONDARY = "tap w-full rounded-2xl border-[1.5px] border-line bg-white py-4 text-lg font-bold disabled:opacity-60";

function Notice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={CARD} role="status">
      <p className="text-lg font-bold">{title}</p>
      <div className="mt-2 space-y-1 text-[16px] text-ink-sub">{children}</div>
    </section>
  );
}

export default function NotificationSettingsPage() {
  const [state, setState] = useState<PushState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    getPushState()
      .then(setState)
      .catch(() => setState("unsupported"));
  }, []);

  useEffect(() => {
    refresh();
    // 브라우저 설정에서 알림을 허용·차단하고 돌아오면 화면을 다시 맞춤
    document.addEventListener("visibilitychange", refresh);
    return () => document.removeEventListener("visibilitychange", refresh);
  }, [refresh]);

  const run = async (action: () => Promise<PushState>, failMessage: string) => {
    setBusy(true);
    setError("");
    try {
      setState(await action());
    } catch {
      setError(failMessage);
    } finally {
      setBusy(false);
    }
  };

  if (state === null) return <p className="px-5 pt-4 text-ink-sub">불러오는 중이에요…</p>;

  return (
    <div className="space-y-4 px-5 pt-2 pb-10">
      <h2 className="text-xl font-bold">이 기기 알림</h2>
      {state === "on" && (
        <Notice title="알림이 켜져 있어요">
          <p>복용 시간이 되면 이 기기로 알려 드려요.</p>
          <p>잠금 화면에 보여도 괜찮게, 약 이름은 알림에 넣지 않아요.</p>
        </Notice>
      )}
      {state === "off" && (
        <Notice title="알림이 꺼져 있어요">
          <p>켜면 복용 시간이 되었을 때 이 기기로 알려 드려요.</p>
          <p>알림 허용 창이 뜨면 [허용]을 눌러 주세요.</p>
        </Notice>
      )}
      {state === "denied" && (
        <Notice title="알림이 꺼져 있어요">
          <p>이 기기에서 다올의 알림을 막아 둔 상태예요.</p>
          <p>브라우저(또는 휴대폰) 설정에서 다올의 알림을 허용한 뒤 이 화면으로 돌아와 주세요.</p>
        </Notice>
      )}
      {state === "needs-install" && (
        <Notice title="홈 화면에 추가하면 켤 수 있어요">
          <p>아이폰은 홈 화면에 추가한 다올 앱에서만 알림을 켤 수 있어요.</p>
          <ol className="list-decimal pl-5">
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

      {state === "off" && (
        <button type="button" className={PRIMARY} disabled={busy} onClick={() => void run(enablePush, "알림을 켜지 못했어요. 다시 시도해 주세요")}>
          {busy ? "켜는 중…" : "알림 켜기"}
        </button>
      )}
      {state === "on" && (
        <button type="button" className={SECONDARY} disabled={busy} onClick={() => void run(disablePush, "알림을 끄지 못했어요. 다시 시도해 주세요")}>
          {busy ? "끄는 중…" : "알림 끄기"}
        </button>
      )}
      {error && (
        <p role="alert" className="text-[16px] text-[#c0502a]">
          {error}
        </p>
      )}
      <PartnerSection />
    </div>
  );
}
