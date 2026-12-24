import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/app/providers/AuthProvider";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { deletePrescription, getPrescription, updatePrescription, type PrescriptionDetail } from "@/shared/api/prescriptions";
import LoadStatus from "@/shared/ui/LoadStatus";
import { fieldErrors, readChanges } from "../prescriptionChanges";
import PrescriptionMeta from "./PrescriptionMeta";
import PrescriptionEditor, { DrugName } from "./PrescriptionEditor";

const PREVIEW_COUNT = 3;

function DeleteDrugList({ items }: { items: PrescriptionDetail["items"] }) {
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  const remaining = items.length - PREVIEW_COUNT;
  return (
    <>
      <ul id={listId} className="mt-3 space-y-3 border-t border-line pt-3">
        {(expanded ? items : items.slice(0, PREVIEW_COUNT)).map((item) => (
          <li key={item.prescription_item_id}><DrugName name={item.drug_name} /></li>
        ))}
      </ul>
      {remaining > 0 && (
        <button
          type="button"
          aria-expanded={expanded}
          aria-controls={listId}
          className="tap mt-2 w-full rounded-xl bg-white font-bold text-olive-ink"
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? "약 목록 접기" : `나머지 약 ${remaining}개 보기`}
        </button>
      )}
    </>
  );
}

export type Result = PrescriptionDetail | "deleted" | "missing" | "unknown";

type Props = {
  id: number;
  titleId: string;
  deleting: boolean;
  saving: boolean;
  setSaving: (saving: boolean) => void;
  dirty: boolean;
  setDirty: (dirty: boolean) => void;
  close: () => void;
  onDone: (result: Result) => void;
};

export default function PrescriptionForm({ id, titleId, deleting, saving, setSaving, dirty, setDirty, close, onDone }: Props) {
  const { me, startKakao } = useAuth();
  const [detail, setDetail] = useState<PrescriptionDetail | null>(null);
  const [retry, setRetry] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [message, setMessage] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [unknown, setUnknown] = useState(false);
  const [missing, setMissing] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const blocked = deleting && (me?.is_demo || forbidden);
  const deleteError = useRef<HTMLParagraphElement>(null);
  const recovery = useRef<HTMLButtonElement>(null);
  const restriction = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!deleting || saving) return;
    const target = recovery.current ?? restriction.current ?? deleteError.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "nearest" });
  }, [deleting, saving, blocked, missing, unknown, message]);

  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (blocked) return;
    let active = true;
    getPrescription(id)
      .then((data) => { if (active) setDetail(data); })
      .catch((error) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 404) setMissing(true);
        else setLoadError("처방을 불러오지 못했어요");
      });
    return () => { active = false; };
  }, [id, retry, blocked]);

  const focusError = useRef(false);
  function showErrors(next: Record<string, string>) {
    focusError.current = true;
    setErrors(next);
  }

  useEffect(() => {
    if (!focusError.current) return;
    focusError.current = false;
    const field = form.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    field?.focus({ preventScroll: true });
    field?.parentElement?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [errors]);

  if (blocked) return (
    <div ref={restriction} tabIndex={-1} role="group" aria-label="데모 회원은 처방을 삭제할 수 없어요" className="overflow-y-auto p-5">
      <DemoKakaoNotice message="처방 삭제는 카카오로 시작하면 쓸 수 있어요" onStart={startKakao} />
    </div>
  );
  if (unknown) return (
    <div className="overflow-y-auto p-5">
      <p role="alert" className="break-keep">삭제 결과를 확인하지 못했어요. 내 약 목록에서 처방이 남아 있는지 확인해 주세요.</p>
      <button ref={recovery} type="button" className="tap mt-4 w-full rounded-xl bg-olive font-bold text-white" onClick={() => onDone("unknown")}>목록에서 확인</button>
    </div>
  );
  if (missing) return (
    <div className="overflow-y-auto p-5">
      <p role="alert">이 처방을 더 이상 찾을 수 없어요.</p>
      <button ref={recovery} type="button" className="tap mt-4 w-full rounded-xl bg-olive font-bold text-white" onClick={() => onDone("missing")}>목록 새로고침</button>
    </div>
  );
  if (loadError) return <LoadStatus error={loadError} onRetry={() => {
    setLoadError("");
    setRetry((n) => n + 1);
  }} />;
  if (!detail) return <LoadStatus />;

  function trackChanges(event: FormEvent<HTMLFormElement>) {
    if (!detail || deleting || saving) return;
    const change = readChanges(detail, new FormData(event.currentTarget));
    setDirty(Object.keys(change.body).length > 0);
    const field = event.target;
    if (!(field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement)) return;
    const name = field.name;
    if (!errors[name]) return;
    const next = { ...errors };
    if (change.errors[name]) next[name] = change.errors[name];
    else delete next[name];
    setErrors(next);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || saving) return;
    if (deleting && (!(event.nativeEvent instanceof SubmitEvent) || !event.nativeEvent.submitter)) return;
    const change = deleting ? null : readChanges(detail, new FormData(event.currentTarget));
    setMessage("");
    if (change) {
      showErrors(change.errors);
      if (Object.keys(change.errors).length) return;
      if (!Object.keys(change.body).length) return;
    }
    setSaving(true);
    try {
      if (change) {
        onDone(await updatePrescription(id, change.body));
      } else {
        await deletePrescription(id);
        onDone("deleted");
      }
    } catch (error) {
      if (deleting && (!(error instanceof ApiError) || error.status >= 500 || error.status === 408)) {
        setUnknown(true);
      } else if (error instanceof ApiError) {
        if (error.status === 404) { setDirty(false); setMissing(true); }
        else if (error.code === "DEMO_NOT_ALLOWED") setForbidden(true);
        else {
          const fields = change && error.fields ? fieldErrors(error.fields, change.body) : {};
          const hasInlineError = Object.keys(fields).some((key) => form.current?.elements.namedItem(key));
          if (hasInlineError) showErrors(fields);
          setMessage(error.fields?.body ?? (hasInlineError ? "" : error.message));
        }
      } else {
        setMessage("처리 결과를 확인하지 못했어요. 목록에서 다시 확인해 주세요.");
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <form ref={form} onChange={trackChanges} onSubmit={submit} className="flex min-h-0 flex-col">
      <div className="overflow-y-auto overscroll-contain px-5 pt-2 pb-5">
        {deleting ? (
          <>
            {message && (
              <p ref={deleteError} tabIndex={-1} className="mb-3 scroll-mt-2 break-keep text-error wrap-anywhere">{message}</p>
            )}
            <p className="text-lg font-bold">이 처방을 삭제할까요?</p>
            <p id={`${titleId}-warning`} className="mt-1 break-keep">
              약과 시간표, 지난 복약 기록, 가이드도 함께 삭제돼요. <strong className="inline-block text-error">되돌릴 수 없어요.</strong>
            </p>
            <div className="mt-4 rounded-2xl bg-cream p-4">
              <div id={`${titleId}-target`}>
                <p className="font-bold text-olive-ink wrap-anywhere">{detail.hospital_name || "병원 이름 없음"}</p>
                <PrescriptionMeta prescription={detail} count={detail.items.length} />
              </div>
              <DeleteDrugList items={detail.items} />
            </div>
            <details className="mt-2">
              <summary className="tap cursor-pointer content-center break-keep font-bold text-olive-ink">진료 질문과 화단은 어떻게 되나요?</summary>
              <div className="space-y-2 break-keep text-ink-sub">
                <p>이 처방에서 자동으로 만든 질문 중 ‘물어봤어요’를 누르지 않은 질문은 지워져요.</p>
                <p>‘물어봤어요’를 누른 질문과 직접 쓰거나 버튼으로 추가한 질문은 남아요.</p>
                <p>오늘의 꽃과 포인트, 복약 통계는 달라질 수 있어요. 지난날의 꽃과 그때 받은 포인트는 그대로예요.</p>
              </div>
            </details>
          </>
        ) : (
          <fieldset disabled={saving} className="min-w-0">
            <PrescriptionEditor detail={detail} errors={errors} />
          </fieldset>
        )}
      </div>
      <div className="shrink-0 border-t border-line px-5 pt-4 pb-[max(16px,env(safe-area-inset-bottom))] [@media(max-height:440px)]:pt-2 [@media(max-height:440px)]:pb-[max(8px,env(safe-area-inset-bottom))]">
        {deleting && <span role="status" className="sr-only">{saving ? "삭제 중…" : ""}</span>}
        {!deleting && message && <p role="alert" className="mb-3 text-error">{message}</p>}
        <div className="flex gap-2">
          <button type="button" className="tap flex-1 rounded-2xl bg-surface-muted font-bold" onClick={close} disabled={saving}>취소</button>
          <button
            type="submit"
            disabled={saving || (!deleting && !dirty)}
            aria-label={deleting ? "처방 삭제" : undefined}
            className={`tap flex-1 rounded-2xl font-bold text-white disabled:opacity-60 ${deleting ? "bg-error" : "bg-olive"}`}
          >
            {deleting ? (saving ? "삭제 중…" : "처방 삭제") : (saving ? "처리 중…" : "저장")}
          </button>
        </div>
      </div>
    </form>
  );
}
