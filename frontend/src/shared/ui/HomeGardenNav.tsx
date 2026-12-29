import { Link } from "react-router";

// 홈(A-2)과 내 화단(A-3) 위쪽의 넘기기 줄: 화단은 홈의 왼쪽. 가운데 점 2개로 지금 화면을 표시 (와이어프레임 A-2)
// disabled: 복용 기록을 저장하는 동안 이동을 막음
interface Props {
  current: "garden" | "home";
  disabled?: boolean;
}

export default function HomeGardenNav({ current, disabled = false }: Props) {
  const link = "tap flex items-center text-base text-ink-sub";
  return (
    <nav aria-label="홈과 내 화단 넘기기" className="mx-4 grid grid-cols-3 items-center lg:hidden">
      {current === "home" ? (
        <Link
          to="/garden"
          aria-disabled={disabled}
          tabIndex={disabled ? -1 : undefined} // 저장 중에는 키보드 탭 이동으로도 못 가게
          onClick={(e) => disabled && e.preventDefault()}
          className={`${link} ${disabled ? "opacity-40" : ""}`}
        >
          ‹ 내 화단
        </Link>
      ) : (
        <span />
      )}
      <span aria-hidden="true" className="flex justify-center gap-2">
        {(["garden", "home"] as const).map((page) => (
          <span key={page} className={`size-2 rounded-full ${page === current ? "bg-olive" : "bg-line"}`} />
        ))}
      </span>
      {current === "garden" && (
        <Link to="/" className={`${link} justify-end`}>
          홈 ›
        </Link>
      )}
    </nav>
  );
}
