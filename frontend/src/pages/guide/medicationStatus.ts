import type { GuideStatus } from "./api/guide";

// PC에서 함께 열린 목록에만 상세의 복약 상태를 전달한다.
type Listener = (prescriptionId: number, status: GuideStatus) => void;
const listeners = new Set<Listener>();

export function onMedicationStatus(listener: Listener) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function notifyMedicationStatus(prescriptionId: number, status: GuideStatus) {
  listeners.forEach((listener) => listener(prescriptionId, status));
}
