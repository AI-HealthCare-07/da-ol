import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/shared/api/client";

// F-1 진료 준비에 추가 (REQ-CHAT-005·MED-015, 명세 7-E)
interface Props {
  text: string;
  onClose: () => void;
  onSave: (text: string) => Promise<string>;
}

export default function VisitSaveDialog({ text, onClose, onSave }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [question, setQuestion] = useState(text);
  const [savedText, setSavedText] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const trimmed = question.trim();
  const length = Array.from(trimmed).length;
  const invalid = length === 0 || length > 200;

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    return () => element.close();
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving || invalid) return;
    setSaving(true);
    setError("");
    try {
      const result = await onSave(trimmed);
      if (result === trimmed) {
        onClose();
        return;
      }
      setSavedText(result);
    } catch (err) {
      setError(err instanceof ApiError ? err.fields?.question_text || err.message : "질문을 저장하지 못했어요. 다시 시도해 주세요.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      aria-labelledby="visit-save-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!saving) onClose();
      }}
      className="m-auto max-h-[90dvh] w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white p-4 text-ink backdrop:bg-ink/40"
    >
      {savedText !== null ? (
        <>
          <h2 id="visit-save-title" className="text-xl font-extrabold text-olive-ink">저장된 질문 확인</h2>
          <p className="mt-2 break-keep text-ink-sub">입력한 내용과 달라요. 진료 준비에 저장된 질문을 확인해 주세요.</p>
          <p className="mt-4 rounded-2xl bg-cream p-4 text-lg font-semibold whitespace-pre-wrap [overflow-wrap:anywhere]">{savedText}</p>
          <button type="button" autoFocus onClick={onClose} className="tap olive-action mt-4 w-full rounded-2xl font-bold">확인</button>
        </>
      ) : (
        <form onSubmit={submit}>
          <h2 tabIndex={-1} id="visit-save-title" className="text-xl font-extrabold text-olive-ink">진료 준비에 추가</h2>
          <p className="mt-2 break-keep text-ink-sub">저장한 뒤에는 질문을 고칠 수 없어요. 내용을 확인해 주세요.</p>
          <label htmlFor="visit-question" className="mt-4 block font-bold">병원에 물어볼 질문</label>
          <textarea
            id="visit-question"
            aria-describedby="visit-count visit-error"
            aria-invalid={invalid}
            rows={4}
            value={question}
            disabled={saving}
            onChange={(event) => {
              setQuestion(event.target.value);
              setError("");
            }}
            className="mt-2 block w-full rounded-2xl border border-olive-line p-2 leading-7"
          />
          <p id="visit-count" className={invalid ? "mt-2 text-error" : "mt-2 text-right text-ink-sub"}>
            {length > 200 ? "200자 이내로 줄여 주세요. " : length === 0 ? "질문을 입력해 주세요. " : ""}
            {length}/200자
          </p>
          <p id="visit-error" role="alert" className="mt-2 text-error empty:hidden">{error}</p>
          <div className="mt-4 flex gap-2 font-bold">
            <button type="button" disabled={saving} onClick={onClose} className="tap flex-1 rounded-2xl bg-olive-soft text-olive-ink">취소</button>
            <button type="submit" disabled={invalid || saving} className="tap olive-action flex-1 rounded-2xl disabled:opacity-50">
              {saving ? "저장 중…" : "저장하기"}
            </button>
          </div>
        </form>
      )}
    </dialog>
  );
}
