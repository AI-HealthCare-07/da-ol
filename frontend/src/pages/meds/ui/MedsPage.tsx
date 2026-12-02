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
            {/* 탭: 복용 중 / 복용 종료 (처방 단위, 와이어프레임 C-1). 기준은 서버가 날짜로 계산(명세 5-0 '복용 중') */}
            <div className="mb-4 grid grid-cols-2 gap-2">
                {/* as const: value를 그냥 string이 아니라 "active" | "ended"로 고정해서 setTab(PrescriptionTab)에 바로 넣을 수 있게 */}
                {([
                    { value: "active", label: "복용 중"},
                    { value: "ended", label: "복용 종료"},
                ] as const).map((t) => (
                    <button
                        key={t.value}
                        type="button"
                        onClick={() => setTab(t.value)} // tab이 바뀌면 위 useEffect([tab])가 목록을 다시 불러와요
                        aria-pressed={tab === t.value} // 화면 읽기 프로그램에 "선택됨"을 알려 줘요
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