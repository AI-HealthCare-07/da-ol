// 조회 전용. 저장이나 구매는 이 버튼으로 다시 요청하지 않는다.
type Props = { error?: never; onRetry?: never } | { error: string; onRetry: () => void };

export default function LoadStatus({ error, onRetry }: Props) {
  if (!error) return <p role="status" className="px-4 py-6 text-center text-ink-sub">불러오는 중…</p>;

  return (
    <div className="px-4 py-6 text-center">
      <p role="alert" className="break-keep text-ink-sub">{error}</p>
      <button type="button" className="tap mt-4 rounded-xl border-[1.5px] border-line bg-white px-6 font-bold" onClick={onRetry}>
        다시 시도
      </button>
    </div>
  );
}
