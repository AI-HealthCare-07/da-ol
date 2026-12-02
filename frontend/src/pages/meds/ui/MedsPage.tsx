import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getPrescriptions, type PrescriptionListResponse, type PrescriptionTab } from "@/shared/api/prescriptions";

// C-1 내 약 목록 (REQ-MED-002, 명세 5장 GET /prescriptions)

export default function MedsPage() {
    const [tab, setTab] = useState<PrescriptionTab>("active");
    const [data, setData] = useState<PrescriptionListResponse | null>(null);
    const [error, setError] = useState("");

    // [tab]: 탭 버튼이 setTab으로 tab을 바꾸면 이 effect가 다시 실행돼서 그 탭의 목록을 새로 불러와요.
    useEffect(() => {
        setData(null); // 이전 탭의 목록이 잠깐 보이지 않게 비우고 "불러오는 중"부터 보여 줘요
        setError("");
        getPrescriptions(tab)
            .then(setData)
            .catch(() => setError("내 약을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
    }, [tab]);

    return (
        <div className="px-5 pt-2">
            <div className="mb-4 grid grid-cols-2 gap-2">
                {([
                    { value: "active", label: "복용 중"},
                    { value: "ended", label: "복용 종료"},
                ] as const).map((t) => (
                    <button
                        key={t.value}
                        type="button"
                        onClick={() => setTab(t.value)}
                        aria-pressed={tab === t.value}
                        className={`tap rounded-xl border-[1.5px] ${
                            tab === t.value ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"
                        }`}
                    >
                        {t.label}
                    </button>
                ))}
            </div>
            {error && <p className="py-10 text-center text-ink-sub">{error}</p>}
            {!error && !data && <p className="py-10 text-center text-ink-sub">불러오는 중...</p>}
            {data && data.items.length === 0 && (
                <div className="py-16 text-center">
                    <p className="text-lg">등록한 약이 없어요</p>
                    <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-leaf px-6 text-lg font-bold text-white">
                        처방 등록하기
                    </Link>
                </div>
            )}
            {data && data.items.length > 0 && <p>처방 {data.total}개</p>}
        </div>
    );
}