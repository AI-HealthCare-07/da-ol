// F-1 진료 준비 질문 목록·삭제 (REQ-MED-015, 명세 7-E)
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "@/shared/api/client";
import { deleteVisitQuestion, listVisitQuestions, type VisitQuestion } from "../api/visitQuestions";

interface Props {
  onClose: () => void;
  onChange: (items: VisitQuestion[]) => void;
}

export default function VisitListDialog({ onClose, onChange }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const confirm = useRef<HTMLDialogElement>(null);
  const [items, setItems] = useState<VisitQuestion[] | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [failure, setFailure] = useState("");
  const [target, setTarget] = useState<VisitQuestion | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");

  useLayoutEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  useLayoutEffect(() => {
    const node = confirm.current;
    if (!node || !target) return;
    node.showModal();
    return () => node.close();
  }, [target]);

  useEffect(() => {
    let active = true;
    listVisitQuestions()
      .then((questions) => {
        if (!active) return;
        setItems(questions);
        onChange(questions);
      })
      .catch((e: unknown) => {
        if (active) setFailure(e instanceof ApiError ? e.message : "질문 목록을 불러오지 못했어요");
      });
    return () => { active = false; };
  }, [attempt, onChange]);

  const reload = () => {
    setItems(null);
    setFailure("");
    setAttempt((prev) => prev + 1);
  };

  const remove = async () => {
    if (!items || !target || deleting) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await deleteVisitQuestion(target.id);
      const next = items.filter((item) => item.id !== target.id);
      setItems(next);
      onChange(next);
      setTarget(null);
    } catch (e) {
      if (e instanceof ApiError && e.code === "NOT_FOUND") {
        setTarget(null);
        reload();
      } else {
        setDeleteError(e instanceof ApiError ? e.message : "질문을 삭제하지 못했어요. 다시 시도해 주세요");
      }
    } finally {
      setDeleting(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      aria-labelledby="visit-list-title"
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      className="m-auto max-h-[85dvh] w-[min(520px,calc(100%-2rem))] overscroll-contain rounded-3xl bg-white text-ink shadow-card backdrop:bg-ink/40"
    >
      <div className="sticky top-0 flex items-center justify-between gap-2 bg-white px-4 py-2">
        <h2 id="visit-list-title" className="text-xl font-extrabold">진료 준비</h2>
        <button type="button" onClick={onClose} className="tap rounded-xl px-2 font-bold text-olive-ink hover:bg-olive-soft">닫기</button>
      </div>
      <div className="space-y-6 px-4 pb-6">
        {failure ? (
          <div className="text-center">
            <p role="alert" className="text-error">{failure}</p>
            <button type="button" className="tap mt-2 rounded-2xl bg-olive-soft px-4 font-bold text-olive-ink" onClick={reload}>다시 시도</button>
          </div>
        ) : items === null ? (
          <p role="status" className="text-center text-ink-sub">질문을 불러오고 있어요</p>
        ) : items.length === 0 ? (
          <p role="status" className="text-center text-ink-sub">지금은 확인할 질문이 없어요</p>
        ) : (["hospital", "pharmacy"] as const).map((group) => {
          const rows = items.filter((item) => item.target === group);
          if (!rows.length) return null;
          return (
            <section key={group}>
              <h3 className="mb-2 font-bold text-olive-ink">
                {group === "hospital" ? "병원에" : "약국에"} 물어볼 것 · {rows.length}개
              </h3>
              <ul className="space-y-2">
                {rows.map((item) => (
                  <li key={item.id} className="rounded-2xl bg-cream p-4 [overflow-wrap:anywhere]">
                    {item.source === "auto" && (
                      <div className="mb-2">
                        <p className="font-bold text-olive-ink">{item.reason_label}</p>
                        {item.drug_name && <p className="text-ink-sub">관련 약 · {item.drug_name}</p>}
                      </div>
                    )}
                    <p className="text-lg font-semibold whitespace-pre-wrap">{item.question_text}</p>
                    {item.answer_memo && <p className="mt-2 whitespace-pre-wrap text-ink-sub">답변 메모 · {item.answer_memo}</p>}
                    <div className="mt-2 flex flex-wrap items-center justify-end gap-2">
                      {item.is_resolved && <span className="font-bold text-olive-ink">해결됨</span>}
                      {item.is_asked && <span className="font-bold text-olive-ink">물어봤어요</span>}
                      <button
                        type="button"
                        aria-label={`${item.question_text} 질문 삭제`}
                        className="tap ml-auto rounded-xl bg-white px-4 font-bold text-error hover:bg-error-soft"
                        onClick={() => { setDeleteError(""); setTarget(item); }}
                      >
                        삭제
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
      {target && (
        <dialog
          ref={confirm}
          aria-labelledby="visit-delete-title"
          onCancel={(e) => { e.stopPropagation(); e.preventDefault(); if (!deleting) setTarget(null); }}
          className="m-auto w-[min(400px,calc(100%-2rem))] overscroll-contain rounded-3xl bg-white p-4 text-ink shadow-card backdrop:bg-ink/40"
        >
          <h2 id="visit-delete-title" className="text-xl font-bold">이 질문을 삭제할까요?</h2>
          <p className="mt-2 [overflow-wrap:anywhere]">{target.question_text}</p>
          <p className="mt-2 text-ink-sub">삭제하면 {target.answer_memo ? "답변 메모도 함께 지워져요" : "되돌릴 수 없어요"}</p>
          {deleteError && <p className="mt-2 text-error" role="alert">{deleteError}</p>}
          <div className="mt-6 flex gap-2">
            <button type="button" disabled={deleting} className="tap flex-1 rounded-2xl bg-surface-muted font-bold" onClick={() => setTarget(null)}>취소</button>
            <button type="button" disabled={deleting} className="tap flex-1 rounded-2xl bg-error font-bold text-white" onClick={() => void remove()}>
              {deleting ? "삭제 중" : "삭제"}
            </button>
          </div>
        </dialog>
      )}
    </dialog>
  );
}
