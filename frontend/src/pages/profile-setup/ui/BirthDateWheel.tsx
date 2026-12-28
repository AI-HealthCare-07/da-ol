import { useEffect, useRef, useState } from "react";

const ROW_HEIGHT = 48;

function Wheel({ label, min, max, value, onChange }: {
  label: string;
  min: number;
  max: number;
  value: number;
  onChange: (value: number) => void;
}) {
  const list = useRef<HTMLDivElement>(null);
  const initialScroll = useRef((value - min) * ROW_HEIGHT);
  const select = (next: number) => {
    const clamped = Math.max(min, Math.min(max, next));
    if (list.current) list.current.scrollTop = (clamped - min) * ROW_HEIGHT;
    onChange(clamped);
  };

  // 부모 확인창이 열린 뒤에 휠을 초기 위치로 이동합니다.
  useEffect(() => {
    if (list.current) list.current.scrollTop = initialScroll.current;
  }, []);

  return (
    <div
      ref={list}
      role="listbox"
      aria-label={label}
      aria-activedescendant={`birth-${label}-${value}`}
      tabIndex={0}
      className="h-36 snap-y snap-mandatory overflow-y-auto overscroll-contain rounded-xl bg-surface-muted py-12 text-center [scrollbar-width:none] focus-visible:outline-2 focus-visible:outline-olive"
      onScroll={(event) => onChange(Math.max(min, Math.min(max, min + Math.round(event.currentTarget.scrollTop / ROW_HEIGHT))))}
      onKeyDown={(event) => {
        const next = { ArrowUp: value - 1, ArrowDown: value + 1, Home: min, End: max }[event.key];
        if (next === undefined) return;
        event.preventDefault();
        select(next);
      }}
    >
      {Array.from({ length: max - min + 1 }, (_, index) => min + index).map((option) => (
        <div
          key={option}
          id={`birth-${label}-${option}`}
          role="option"
          aria-selected={option === value}
          onClick={() => select(option)}
          className="flex h-12 cursor-pointer snap-center items-center justify-center tabular-nums text-ink-sub aria-selected:bg-olive-soft aria-selected:font-bold aria-selected:text-olive-ink"
        >
          {option}{label}
        </div>
      ))}
    </div>
  );
}

export default function BirthDateWheel({ birth, today, onCancel, onConfirm }: {
  birth: string;
  today: string;
  onCancel: () => void;
  onConfirm: (date: string) => void;
}) {
  const [currentYear, currentMonth, currentDay] = today.split("-").map(Number);
  const [initialYear, initialMonth, initialDay] = (birth || "1970-01-01").split("-").map(Number);
  const [year, setYear] = useState(initialYear);
  const [month, setMonth] = useState(initialMonth);
  const [day, setDay] = useState(initialDay);
  const maxMonth = year === currentYear ? currentMonth : 12;
  const selectedMonth = Math.min(month, maxMonth);
  const maxDay = year === currentYear && selectedMonth === currentMonth
    ? currentDay
    : new Date(year, selectedMonth, 0).getDate();
  const selectedDay = Math.min(day, maxDay);

  return (
    <>
      <div className="grid grid-cols-[1.25fr_1fr_1fr] gap-2">
        <Wheel label="년" min={1900} max={currentYear} value={year} onChange={setYear} />
        <Wheel label="월" min={1} max={maxMonth} value={selectedMonth} onChange={setMonth} />
        <Wheel label="일" min={1} max={maxDay} value={selectedDay} onChange={setDay} />
      </div>
      <div className="mt-4 grid shrink-0 grid-cols-2 gap-2">
        <button type="button" onClick={onCancel} className="tap rounded-2xl bg-surface-muted py-2 text-lg font-bold">
          취소
        </button>
        <button
          type="button"
          className="tap rounded-2xl olive-action py-2 text-lg font-bold"
          onClick={() => onConfirm([year, selectedMonth, selectedDay].map((part) => String(part).padStart(2, "0")).join("-"))}
        >
          확인
        </button>
      </div>
    </>
  );
}
