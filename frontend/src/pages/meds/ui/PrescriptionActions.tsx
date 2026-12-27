import { useId, useRef, useState } from "react";
import type { PrescriptionSummary } from "@/shared/api/prescriptions";
import PrescriptionMeta from "./PrescriptionMeta";
import PrescriptionForm, { type Result } from "./PrescriptionForm";

type Props = {
  prescription: PrescriptionSummary;
  hospital: string;
  date: string;
  onChange: (result: Result) => void;
};
type View = "처방 관리" | "처방 수정" | "처방 삭제";

export default function PrescriptionActions({ prescription, hospital, date, onChange }: Props) {
  const firstDrug = prescription.items[0]?.drug_name;
  const remaining = prescription.drug_count - 1;
  const dateYear = (prescription.prescribed_date || prescription.created_at).slice(0, 4);
  const summary = firstDrug ? firstDrug + (remaining > 0 ? ` 외 ${remaining}개` : "") : "";
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const closeButton = useRef<HTMLButtonElement>(null);
  const [view, setView] = useState<View>("처방 관리");

  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const discard = useRef<HTMLDialogElement>(null);
  const lastField = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const discardTitle = useId();
  const close = () => dialog.current?.close();
  function requestClose() {
    if (saving) return;
    if (dirty) discard.current?.showModal();
    else close();
  }
  function choose(next: View) {
    setView(next);
    closeButton.current?.focus();
  }

  return (
    <>
      <button
        type="button"
        className="tap grid size-12 place-items-center rounded-full text-olive-ink hover:bg-white/70"
        aria-label={[`${hospital} ${dateYear}년 ${date}`, summary, "처방 관리"].filter(Boolean).join(", ")}
        aria-haspopup="dialog"
        onClick={() => {
          setView("처방 관리");
          dialog.current?.showModal();
        }}
      >
        <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="currentColor">
          <circle cx="12" cy="5" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="12" cy="19" r="2" />
        </svg>
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={title}
        aria-describedby={view === "처방 삭제" ? `${title}-target ${title}-warning` : undefined}
        className={`fixed inset-0 mx-auto mt-auto mb-0 max-h-[90dvh] w-full max-w-lg overflow-hidden rounded-t-3xl bg-white text-ink shadow-xl backdrop:bg-black/30 sm:mb-auto sm:rounded-3xl ${view === "처방 수정" ? "lg:max-w-2xl" : ""}`}
        onFocusCapture={({ target }) => {
          if (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement) lastField.current = target;
        }}
        onClose={() => {
          lastField.current = null;
          setView("처방 관리");
          setDirty(false);
        }}
        onCancel={(e) => { e.preventDefault(); requestClose(); }}
        onClick={(e) => { if (e.target === e.currentTarget) requestClose(); }}
      >
        <div className="flex max-h-[90dvh] flex-col">
          <div className="flex shrink-0 items-center justify-between px-5 pt-3 [@media(max-height:440px)]:pt-0">
            <h2 id={title} className="text-xl font-extrabold">{view}</h2>
            <button ref={closeButton} type="button" className="tap size-12 rounded-full text-2xl text-ink-sub hover:bg-cream" aria-label="닫기" disabled={saving} onClick={requestClose}>×</button>
          </div>
          {view === "처방 관리" ? (
            <div className="overflow-y-auto px-5 pt-2 pb-[max(20px,env(safe-area-inset-bottom))]">
              <p className="font-bold break-keep text-olive-ink wrap-anywhere">{hospital}</p>
              <PrescriptionMeta prescription={prescription} count={prescription.drug_count} />
              {summary && <p className="mt-2 break-keep wrap-anywhere">{summary}</p>}
              <div className="mt-5 grid gap-2">
                <button type="button" className="tap flex items-center gap-3 rounded-2xl bg-leaf-soft px-4 py-3 font-bold text-olive-ink hover:bg-olive-soft" onClick={() => choose("처방 수정")}>
                  <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
                    <path d="m4 16 12-12a2.83 2.83 0 0 1 4 4L8 20l-5 1zM14 6l4 4" />
                  </svg>
                  처방 수정
                </button>
                <button type="button" className="tap flex items-center gap-3 rounded-2xl px-4 py-3 font-bold text-error hover:bg-error-soft" onClick={() => choose("처방 삭제")}>
                  <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" />
                  </svg>
                  처방 삭제
                </button>
              </div>
            </div>
          ) : (
            <PrescriptionForm
              id={prescription.prescription_id}
              titleId={title}
              deleting={view === "처방 삭제"}
              saving={saving}
              setSaving={setSaving}
              close={requestClose}
              dirty={dirty}
              setDirty={setDirty}
              onDone={(result) => {
                close();
                onChange(result);
              }}
            />
          )}
        </div>
      </dialog>
      <dialog
        ref={discard}
        aria-labelledby={discardTitle}
        onClose={() => {
          if (dialog.current?.open) lastField.current?.focus({ preventScroll: true });
        }}
        className="m-auto w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white p-5 text-ink shadow-card backdrop:bg-ink/20"
      >
        <h2 id={discardTitle} className="text-xl font-bold">저장하지 않고 닫을까요?</h2>
        <p className="mt-2 break-keep text-ink-sub">수정한 내용이 사라져요.</p>
        <div className="mt-5 grid grid-cols-2 gap-2 font-bold">
          <button type="button" className="tap rounded-2xl bg-olive text-white" onClick={() => discard.current?.close()}>계속 작성</button>
          <button type="button" className="tap rounded-2xl bg-surface-muted" onClick={() => { discard.current?.close(); close(); }}>저장 안 함</button>
        </div>
      </dialog>
    </>
  );
}
