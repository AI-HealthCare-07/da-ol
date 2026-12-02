import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getPrescriptions, type PrescriptionListResponse, type PrescriptionTab } from "@/shared/api/prescriptions";

// C-1 내 약 목록 (REQ-MED-002, 명세 5장 GET /prescriptions)

export default function MedsPage() {
    const [tab, setTab] = useState<PrescriptionTab>("active");
    const [data, setData] = useState<PrescriptionListResponse | null>(null);
    const [error, setError] = useState("");

    useEffect(() => {
        setData(null);
        setError("");
        getPrescriptions(tab)
            .then(setData)
            .catch(() => setError("내 약을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
    }, [tab]);

    return (
        <div className="px-5 pt-2">
            {}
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