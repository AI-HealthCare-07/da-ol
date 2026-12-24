interface Props {
  to: string;
  selected: boolean;
}

export default function TabIcon({ to, selected }: Props) {
  const detail = selected ? "white" : "currentColor";
  return (
    <svg
      aria-hidden="true"
      viewBox="-17 -17 34 34"
      className={`shrink-0 ${to === "/register" ? "-mt-3 size-11" : "size-8"} ${selected || to === "/register" ? "text-olive" : "text-[#8c887f]"}`}
      fill={selected ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {to === "/" && (
        <>
          <path d="M-12 0L0-10 12 0 9-2.5V8Q9 11 6 11H-6Q-9 11-9 8V-2.5Z" />
          <path d="M-3 11V5Q-3 2 0 2T3 5V11" stroke={detail} fill={selected ? "white" : "none"} />
        </>
      )}
      {to === "/meds" && (
        <g transform="rotate(-46)">
          <rect x="-13" y="-6.6" width="26" height="13.2" rx="6.6" />
          <path d="M0-6V6" stroke={detail} />
        </g>
      )}
      {to === "/register" && (
        <>
          <circle r="17" fill="currentColor" stroke="none" />
          <path d="M-7 0H7M0-7V7" stroke="white" strokeWidth="1.8" />
        </>
      )}
      {to === "/guides" && (
        <>
          <path d="M0-7Q-6-10.5-11-9V9Q-6 7.5 0 11Q6 7.5 11 9V-9Q6-10.5 0-7Z" />
          <path d="M0-7V11" stroke={detail} />
        </>
      )}
      {to === "/garden" && (
        <>
          <path d="M0 0V-5M0-5Q-8-4-9-10Q-2-11 0-5ZM0-5Q1-12 9-12Q8-5 0-5Z" />
          <path d="M-9 0H9L7 9Q6.5 11 4 11H-4Q-6.5 11-7 9Z" />
          <path d="M-8 3H8" stroke={detail} />
        </>
      )}
      {to === "/my" && (
        <>
          <circle cy="-6" r="5" />
          <path d="M-10 9C-10 0 10 0 10 9Q10 11 8 11H-8Q-10 11-10 9Z" />
        </>
      )}
      {to === "/shop" && (
        <>
          <path d="M-10-1V9Q-10 11-8 11H8Q10 11 10 9V-1M-12-2L-9-10H9L12-2" />
          <path d="M-12-2a4 4 0 0 0 8 0a4 4 0 0 0 8 0a4 4 0 0 0 8 0" stroke={detail} fill="none" />
          <path d="M-4-2L-3-10M4-2L3-10M-3 11V5H3V11" stroke={detail} fill="none" />
        </>
      )}
      {to === "/chat" && (
        <path d="M-7 8.5Q-12 6-12 1V-2Q-12-10-4-10H4Q12-10 12-2V1Q12 9 4 9H-1L-8 12Z" />
      )}
    </svg>
  );
}
