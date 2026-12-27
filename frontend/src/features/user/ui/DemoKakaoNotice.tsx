// 데모 회원이 막힌·마감된 기능을 만났을 때 안내 + [카카오로 시작하기] (2차 REQ-USER-014, 와이어프레임 B-1-1·D-2·데모 마감)
// 버튼 동작(로그아웃 → 카카오 로그인)은 부르는 화면이 AuthProvider의 startKakao로 넘깁니다.

interface Props {
  message: string;
  onStart: () => void;
  className?: string;
}

export default function DemoKakaoNotice({ message, onStart, className = "" }: Props) {
  return (
    <div role="status" className={`rounded-2xl bg-whitegold-light p-4 text-center ${className}`}>
      <p className="break-keep text-[17px] text-ink">{message}</p>
      <button
        type="button"
        className="tap mt-2 w-full rounded-xl bg-[#FEE500] py-2 text-lg font-bold text-[#191919]"
        onClick={onStart}
      >
        카카오로 시작하기
      </button>
    </div>
  );
}
