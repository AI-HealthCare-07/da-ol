import { useSearchParams } from "react-router";
import { MOCK_STATES, type MockState } from "../api/guide";

// [가짜 응답 전용] 개발 서버에서 D-2의 완성·만드는 중·실패 화면을 바꿔 보는 버튼.
// 백엔드 가짜 API의 mock_state와 같이 지웁니다.

const LABEL: Record<MockState, string> = { completed: "완성", in_progress: "만드는 중", failed: "실패" };

export default function MockStateSwitch({ current }: { current: MockState | undefined }) {
  const [, setSearchParams] = useSearchParams();
  return (
    <div>
      {MOCK_STATES.map((s) => (
        <button
          key={s}
          type="button"
          className="tap"
          aria-pressed={(current ?? "completed") === s}
          onClick={() => setSearchParams({ mock_state: s }, { replace: true })}
        >
          {LABEL[s]}
        </button>
      ))}
    </div>
  );
}
