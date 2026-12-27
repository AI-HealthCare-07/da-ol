import type { PrescriptionSummary } from "@/shared/api/prescriptions";
import { monthDay } from "@/shared/lib/date";

type Props = {
  prescription: Pick<PrescriptionSummary, "prescribed_date" | "created_at">;
  count: number;
};

export default function PrescriptionMeta({ prescription, count }: Props) {
  const date = prescription.prescribed_date || prescription.created_at.slice(0, 10);
  return (
    <p className="mt-1 flex flex-wrap gap-x-3 text-ink-sub">
      <span className="break-keep">{date.slice(0, 4)}년 {monthDay(date)} {prescription.prescribed_date ? "처방" : "등록"}</span>
      <span className="whitespace-nowrap">약 {count}개</span>
    </p>
  );
}
