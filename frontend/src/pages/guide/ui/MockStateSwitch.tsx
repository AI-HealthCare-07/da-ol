import { useSearchParams } from "react-router";
import { MOCK_STATES, type MockState } from "../api/guide";

// [가짜 응답 전용] 개발 서버에서 D-2의 완성·만드는 중·실패 화면을 바꿔 보는 버튼.
// 백엔드 가짜 API의 mock_state와 같이 지웁니다.

const LABEL: Record<MockState, string> = { completed: "완성", in_progress: "만드는 중", failed: "실패" };

export default function MockStateSwitch({ current }: { current: MockState | undefined }) {
  const [, setSearchParams] = useSearchParams();
  return (
    <div className="mb-3 flex items-center gap-2 rounded-xl border border-dashed border-line p-2 text-[14px]">
      <span className="text-ink-sub">개발용</span>
      {MOCK_STATES.map((s) => {
        const on = (current ?? "completed") === s;
        return (
          <button
            key={s}
            type="button"
            className={`tap rounded-full border-[1.5px] px-3 ${on ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"}`}
            aria-pressed={on}
            onClick={() => setSearchParams({ mock_state: s }, { replace: true })}
          >
            {LABEL[s]}
          </button>
        );
      })}
    </div>
  );
}
