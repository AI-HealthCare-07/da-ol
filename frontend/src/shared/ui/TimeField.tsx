import { useId, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import { isClockTime } from "@/shared/lib/clockTime";

const ROW = 48;
const digits = (n: number) => String(n).padStart(2, "0");
const selected = (wheel: HTMLDivElement, count: number) => Math.round(wheel.scrollTop / ROW) % count;

interface WheelProps {
  unit: "시" | "분";
  wheel: RefObject<HTMLDivElement | null>;
  value: number;
  change: (value: number) => void;
}

function Wheel({ unit, wheel, value, change }: WheelProps) {
  const count = unit === "시" ? 24 : 60;
  const max = count - 1;
  const move = (n: number) => {
    if (!wheel.current) return;
    wheel.current.scrollTo({ top: (count + (n + count) % count) * ROW });
    change(selected(wheel.current, count));
  };

  return (
    <div
      ref={wheel}
      role="spinbutton"
      aria-label={unit}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-valuetext={`${value}${unit}`}
      tabIndex={0}
      className="flex-1 snap-y snap-mandatory overflow-y-auto overscroll-contain rounded-2xl tabular-nums [scrollbar-width:none] outline-0 group-data-keyboard:focus:outline-2 group-data-keyboard:focus:outline-olive [--side-rows:2] [@media(max-height:440px)]:[--side-rows:1]"
      style={{ height: `calc(${ROW}px * (1 + 2 * var(--side-rows)))`, paddingBlock: `calc(${ROW}px * var(--side-rows))` }}
      onScroll={(e) => change(selected(e.currentTarget, count))}
      onScrollEnd={(e) => {
        // 끝을 넘어간 경우 관성이 멈춘 뒤 같은 숫자가 있는 가운데 묶음으로 돌아간다.
        const node = e.currentTarget;
        if (node.scrollTop < count * ROW || node.scrollTop >= count * 2 * ROW) {
          move(selected(node, count));
        }
      }}
      onKeyDown={(e) => {
        const keys: Record<string, number> = {
          ArrowUp: value - 1, ArrowDown: value + 1, Home: 0, End: max,
          PageUp: value - 5, PageDown: value + 5,
        };
        if (!Object.hasOwn(keys, e.key)) return;
        e.preventDefault();
        move(keys[e.key]);
      }}
    >
      {Array.from({ length: count * 3 }, (_, n) => (
        <div
          key={n}
          aria-hidden="true"
          className="grid cursor-pointer snap-center place-items-center select-none"
          style={{ height: ROW }}
          onClick={() => move(n)}
        >
          <span className={n % count === value ? "text-3xl font-bold text-olive-ink" : "text-2xl text-ink-sub"}>
            {digits(n % count)}
          </span>
        </div>
      ))}
    </div>
  );
}

interface Props {
  label: string;
  value: string;
  onChange: (time: string) => void;
  disabled?: boolean;
  errorId?: string;
  className?: string;
}

function TimeDialog({ label, value, onChange, close, openedByKeyboard }: Props & { close: () => void; openedByKeyboard: boolean }) {
  const [keyboard, setKeyboard] = useState(openedByKeyboard);
  const dialog = useRef<HTMLDialogElement>(null);
  const hours = useRef<HTMLDivElement>(null);
  const minutes = useRef<HTMLDivElement>(null);
  const [initialHour, initialMinute] = (isClockTime(value) ? value : "00:00").split(":").map(Number);
  const [hour, setHour] = useState(initialHour);
  const [minute, setMinute] = useState(initialMinute);

  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    hours.current!.scrollTop = (24 + initialHour) * ROW;
    minutes.current!.scrollTop = (60 + initialMinute) * ROW;
    return () => node.close();
  }, [initialHour, initialMinute]);

  const confirm = () => {
    // 관성 스크롤 도중에도 화면 가운데에 가장 가까운 숫자를 읽는다.
    onChange(`${digits(selected(hours.current!, 24))}:${digits(selected(minutes.current!, 60))}`);
    close();
  };

  return createPortal(
    <dialog
      ref={dialog}
      aria-label={`${label} 선택`}
      data-keyboard={keyboard || undefined}
      onPointerDownCapture={() => setKeyboard(false)}
      onKeyDownCapture={() => setKeyboard(true)}
      className="group fixed inset-x-0 top-auto bottom-0 mx-auto max-h-dvh w-full max-w-md overscroll-contain rounded-t-3xl bg-white text-ink backdrop:bg-ink/40 sm:inset-y-0 sm:my-auto sm:rounded-3xl"
      onCancel={close}
      onClick={(e) => { if (e.target === e.currentTarget) close(); }}
    >
      <div className="px-5 pt-6 pb-[max(20px,env(safe-area-inset-bottom))] text-center [@media(max-height:440px)]:pt-2 [@media(max-height:440px)]:pb-[max(8px,env(safe-area-inset-bottom))]">
        <h2 className="text-balance text-xl font-extrabold break-keep">{label}</h2>
        <p className="mt-1 font-medium text-olive-ink">{hour < 12 ? "오전" : "오후"} {hour % 12 || 12}시 {digits(minute)}분</p>
        <div className="relative my-4 flex justify-center px-4 [@media(max-height:440px)]:my-2">
          <div className="pointer-events-none absolute inset-x-0 top-1/2 h-12 -translate-y-1/2 rounded-2xl bg-leaf-soft" />
          <div className="relative flex w-full max-w-64 [mask-image:linear-gradient(transparent,black_38%,black_62%,transparent)]">
            <Wheel unit="시" wheel={hours} value={hour} change={setHour} />
            <span aria-hidden="true" className="self-center text-2xl font-bold text-olive-ink">:</span>
            <Wheel unit="분" wheel={minutes} value={minute} change={setMinute} />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2 text-lg font-bold">
          <button type="button" className="tap rounded-2xl bg-surface-muted py-3 text-ink" onClick={close}>취소</button>
          <button type="button" className="tap rounded-2xl olive-action py-3" onClick={confirm}>확인</button>
        </div>
      </div>
    </dialog>,
    document.body,
  );
}

export default function TimeField({ label, value, onChange, disabled, errorId, className }: Props) {
  const [open, setOpen] = useState<"keyboard" | "pointer" | null>(null);
  const hint = useId();
  return (
    <div className={`relative min-w-0 ${className ?? ""}`}>
      <span id={hint} className="sr-only">24시간제, 시와 분을 네 자리 숫자로 입력해 주세요.</span>
      <input
        aria-label={label}
        aria-invalid={!!errorId}
        aria-describedby={errorId ?? hint}
        inputMode="numeric"
        placeholder="--:--"
        className="tap w-full min-w-0 rounded-2xl border-[1.5px] border-olive-line bg-white pr-12 pl-3 text-lg tabular-nums outline-none focus:border-olive disabled:bg-surface-muted disabled:text-ink-sub aria-invalid:scroll-mb-40 aria-invalid:border-error"
        value={value}
        disabled={disabled}
        onChange={(e) => {
          const text = e.target.value;
          if (/^\d{4}$/.test(text)) onChange(`${text.slice(0, 2)}:${text.slice(2)}`);
          else if (/^\d{0,2}:\d{0,2}$|^\d{0,3}$/.test(text)) onChange(text);
        }}
      />
      <button
        type="button"
        className="tap absolute inset-y-0 right-0 grid place-items-center rounded-2xl border-4 border-transparent bg-clip-padding text-olive enabled:hover:bg-leaf-soft enabled:active:bg-leaf-soft"
        aria-label={`${label} 선택`}
        aria-haspopup="dialog"
        disabled={disabled}
        onClick={(e) => setOpen(e.detail === 0 ? "keyboard" : "pointer")}
      >
        <svg aria-hidden="true" className="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 6.5V12l3.5 2" />
        </svg>
      </button>
      {open && <TimeDialog label={label} value={value} onChange={onChange} openedByKeyboard={open === "keyboard"} close={() => setOpen(null)} />}
    </div>
  );
}
