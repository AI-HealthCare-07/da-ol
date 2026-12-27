import { useLayoutEffect, useRef, type ReactNode } from "react";
import DoneCheck from "@/shared/ui/DoneCheck";

// 파트너 화면 두 개가 같이 쓰는 작은 조각

export const CARD = "rounded-2xl bg-white p-5 shadow-sm";
export const PRIMARY = "tap w-full rounded-2xl olive-action py-4 text-lg font-bold";
export const SECONDARY = "tap w-full rounded-2xl border-[1.5px] border-line bg-white py-4 text-lg font-bold disabled:opacity-60";
export const KAKAO = "tap w-full rounded-2xl bg-[#FEE500] py-4 text-lg font-bold text-[#191919]";

// 화면 틀: 하단 탭 없이 가운데 좁은 칸 (로그인 화면과 같은 폭)
export function PartnerFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-screen max-w-[480px] flex-col gap-4 px-4 py-6">
      <header className="grid min-h-8 grid-cols-[1fr_auto_1fr] items-center gap-1">
        <div className="flex items-center gap-1 justify-self-start font-brand text-[18.8px] leading-none text-olive-ink">
          <img src="/icons/logo-mark.png" alt="" className="size-[26px]" />
          <span className="translate-y-px">다올</span>
        </div>
        <h1 className="translate-y-[1.5px] text-lg font-bold whitespace-nowrap">{title}</h1>
      </header>
      {children}
    </div>
  );
}

export function Check({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden
      className={`flex size-[30px] flex-none items-center justify-center rounded-full border-2 text-white ${on ? "border-olive bg-olive" : "border-olive-line bg-white"}`}
    >
      <DoneCheck checked={on} />
    </span>
  );
}

export function Modal({ title, children, onClose, scrollBody }: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  scrollBody?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      role="dialog"
      aria-label={title}
      className={`fixed inset-0 m-0 size-full max-h-none max-w-none items-end justify-center bg-transparent text-ink backdrop:bg-black/30 open:flex sm:items-center ${
        scrollBody ? "overflow-y-auto overscroll-contain" : ""
      }`}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Tab") return;
        const items = e.currentTarget.querySelectorAll<HTMLElement>('button:enabled, [tabindex="0"]');
        const first = items[0];
        const last = items[items.length - 1];
        if (!first || e.target === (e.shiftKey ? first : last)) {
          e.preventDefault();
          (e.shiftKey ? last : first)?.focus();
        }
      }}
    >
      <div className={`w-full max-w-[480px] rounded-t-3xl bg-white px-4 sm:rounded-3xl ${
        scrollBody ? "flex max-h-dvh flex-col pt-6 pb-[max(24px,env(safe-area-inset-bottom))]" : "py-6"
      }`}>
        <h2 className="mb-2 shrink-0 text-xl font-bold">{title}</h2>
        {children}
      </div>
    </dialog>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="text-[16px] text-[#c0502a]">
      {children}
    </p>
  );
}

// "12월 23일 오후 8:05"
export function kstDateTime(iso: string): string {
  return new Date(iso).toLocaleString("ko-KR", {
    timeZone: "Asia/Seoul",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}
