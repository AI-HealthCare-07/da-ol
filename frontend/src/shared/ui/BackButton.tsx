// 공통 헤더와 건강 프로필 팝업에서 돌아갈 위치는 각 화면이 정합니다.
export default function BackButton({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" className="tap grid size-12 shrink-0 place-items-center rounded-full text-olive-ink hover:bg-olive-soft" onClick={onClick} aria-label="뒤로 가기">
      <svg aria-hidden="true" viewBox="0 0 24 24" className="size-7 fill-none stroke-current stroke-2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M20 12H4m7-7-7 7 7 7" />
      </svg>
    </button>
  );
}
