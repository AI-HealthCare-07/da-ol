const paths = {
  "기본 정보": "M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21a8 7 0 0 1 16 0Z",
  "건강 상태": "M12 21S2 15 2 8.7C2 3 9 2 12 6c3-4 10-3 10 2.7C22 15 12 21 12 21Z M5.5 12H9l2-4 2 8 2-4h3.5",
  "생활 습관": "M4 20 15 9 M6 18C1 6 13 7 20 3c1 12-4 18-14 15Z",
  "생활 일과": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 6v6l4 2",
  "기상": "M3 18h18M6 21h12M6 15a6 6 0 0 1 12 0M12 6V2m-3 3 3-3 3 3M2 10l2 1m16 0 2-1",
  "식사": "M3 4v5a4 4 0 0 0 8 0V4M7 4v17M20 21V3q-5 3-5 11h5",
  "취침": "M21 14A9.5 9.5 0 0 1 10 3a9.5 9.5 0 1 0 11 11Z",
};

export function ProfileIcon({ name }: { name: keyof typeof paths }) {
  return (
    <svg aria-hidden="true" className="size-5 shrink-0 text-olive" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}

export default function ProfileHeading({ title }: { title: Exclude<keyof typeof paths, "기상" | "식사" | "취침"> }) {
  return (
    <h2 className="mb-4 flex items-center gap-2.5 text-xl font-bold">
      <span className="grid size-9 place-items-center rounded-xl bg-leaf-soft"><ProfileIcon name={title} /></span>
      {title}
    </h2>
  );
}
