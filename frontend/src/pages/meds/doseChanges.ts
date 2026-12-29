// C-2에서 저장한 처방 번호와 변경 종류만 현재 열려 있는 C-1 목록에 알린다.
type DoseChange = "time" | "condition";
type Listener = (prescriptionId: number, change: DoseChange) => void;
const listeners = new Set<Listener>();

export function onDoseChanged(listener: Listener) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function notifyDoseChanged(prescriptionId: number, change: DoseChange) {
  listeners.forEach((listener) => listener(prescriptionId, change));
}
