export default function DoneCheck({ checked }: { checked?: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className={checked === undefined ? "size-3" : "size-[18px]"} fill="none" stroke="currentColor" strokeWidth="3.8" strokeLinecap="round" strokeLinejoin="round">
      <path
        d="M4 12 10 18 20 6"
        className={checked === undefined ? undefined : "intake-check"}
        strokeDasharray={checked === undefined ? undefined : "32 40"}
        strokeDashoffset={checked === false ? 36 : 0}
      />
    </svg>
  );
}
