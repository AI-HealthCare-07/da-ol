import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { ApiError } from "@/shared/api/client";
import { getPrescriptionItem, type PrescriptionItemDetail } from "@/shared/api/prescriptions";

// C-2 약 상세 (REQ-MED-002, 명세 5장 GET /prescription-items/{prescription_item_id})

export default function MedItemPage() {
    // 주소 /meds/items/62 → itemId = "62" (글자). 훅(use...)은 컴포넌트 맨 위에서만 부를 수 있어서 여기서 꺼내 둠
    const { itemId } = useParams();
    const [item, setItem] = useState<PrescriptionItemDetail | null>(null);
    const [error, setError] = useState("");

    // [itemId]: 같은 화면에서 다른 약으로 이동하면(주소 번호가 바뀌면) 다시 불러옴.
    // 비워 두면 처음 한 번만 불러와서 이전 약 정보가 계속 보입니다.
    useEffect(() => {
        getPrescriptionItem(Number(itemId)) // API는 숫자를 받아서 글자를 숫자로 바꿈
            .then(setItem)
            // 다른 회원의 약·없는 약은 서버가 404와 "약 정보를 찾을 수 없어요"를 보내서 그 문구를 그대로 보여 줌
            .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "약 정보를 불러오지 못했어요"));
    }, [itemId]);

    if (error) return <p className="px-5 py-10 text-center text-ink-sub">{error}</p>;
    if (!item) return <p className="px-5 py-10 text-center text-ink-sub">불러오는 중...</p>;

    return (
        <div className="px-5 pt-2">
            <h2 className="text-xl font-bold">{item.drug_name}</h2>
            <p className="text-ink-sub">{item.condition_summary}</p>
        </div>
    );
}