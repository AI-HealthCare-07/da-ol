import DoneCheck from "@/shared/ui/DoneCheck";
import fairyCamera from "../assets/fairy-camera.png";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { createScan, type DocType } from "../api/scan";

// B-1-1 업로드 (REQ-OCR-001, 명세 6장 POST /scans, 와이어프레임 B-1-1)
// - 파일 1개 10MB, 합계 30MB, jpg·png·pdf. 화면에서 먼저 막고, 내용 검사(형식·암호·손상)는 서버가 해요.
// - 올린 순서가 페이지 번호라서 ↑↓로 순서를 정해요(확인 화면에서는 못 바꿈).
// - 올리면 바로 B-2 주소(/scans/:id)로 가고, 거기서 읽는 중 → 결과 확인을 이어서 보여 줘요.
// - 종이를 돌려 찍은 사진은 EXIF 방향이 바로(1)라 자동으로 세울 수 없어서, 촬영 안내로 막아요(12/08 PR #198 리뷰).

const KB = 1024;
const MB = 1024 * KB;
const MAX_FILE = 10 * MB;
const MAX_TOTAL = 30 * MB;
const MAX_PAGES = 10; // 파일마다 최소 1쪽이며 PDF의 실제 쪽수는 서버가 셉니다.
const ACCEPT = ["image/jpeg", "image/png", "application/pdf"];

const DOC_TYPES: { value: DocType; label: string; hint: string }[] = [
  { value: "prescription", label: "처방전", hint: "약 받기 전" },
  { value: "pill_envelope", label: "약봉투", hint: "이미 받은 약" },
];

function formatSize(bytes: number) {
  if (bytes < KB) return `${bytes}B`;
  const [unit, suffix] = bytes < MB ? [KB, "KB"] : [MB, "MB"];
  return `${Number((bytes / unit).toFixed(1))}${suffix}`;
}

interface Picked {
  key: number;
  file: File;
}
let nextKey = 1;

export default function ScanUploadPage() {
  const navigate = useNavigate();
  const { me, startKakao } = useAuth();
  const [docType, setDocType] = useState<DocType>("prescription");
  const [files, setFiles] = useState<Picked[]>([]);
  const [rejected, setRejected] = useState<{ name: string; reason: string }[]>([]);
  const rejectedRef = useRef<HTMLDivElement>(null);
  const [uploadError, setUploadError] = useState("");
  const [uploading, setUploading] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const cameraInput = useRef<HTMLInputElement>(null);

  const total = files.reduce((s, f) => s + f.file.size, 0);

  useEffect(() => {
    rejectedRef.current?.scrollIntoView({ block: "nearest" });
  }, [rejected]);

  const addFiles = (list: FileList | null) => {
    if (uploading || !list?.length) return;
    setUploadError("");
    const next = [...files];
    const skipped = [];
    for (const file of Array.from(list)) {
      const reasons = [];
      if (!ACCEPT.includes(file.type)) reasons.push("JPG, PNG, PDF만 올릴 수 있어요");
      if (file.size > MAX_FILE) reasons.push("파일 크기가 10MB를 넘어요");
      if (next.length >= MAX_PAGES) reasons.push(`파일은 최대 ${MAX_PAGES}개까지 선택할 수 있어요`);
      if (reasons.length) skipped.push({ name: file.name, reason: reasons.join(" · ") });
      else next.push({ key: nextKey++, file });
    }
    setFiles(next);
    setRejected(skipped);
  };

  const move = (i: number, dir: -1 | 1) => {
    setUploadError("");
    setFiles((cur) => {
      const next = [...cur];
      [next[i], next[i + dir]] = [next[i + dir], next[i]];
      return next;
    });
  };

  const overTotal = total > MAX_TOTAL;
  const canUpload = files.length > 0 && !overTotal && !uploading;

  const upload = async () => {
    if (!canUpload) return;
    setUploading(true);
    setRejected([]);
    setUploadError("");
    try {
      const res = await createScan(
        files.map((f) => f.file),
        docType,
      );
      void navigate(`/scans/${res.scan_id}`, { replace: true });
    } catch (e) {
      // 목록 끝에서 실패한 경우에만 늘어난 하단 안내 높이만큼 스크롤을 맞춘다.
      const atBottom = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1;
      if (e instanceof ApiError && e.code === "RATE_LIMITED") setUploadError("오늘은 더 이상 올릴 수 없어요. 직접 입력해 주세요");
      else if (e instanceof ApiError && e.code === "TOO_MANY_PAGES") setUploadError(`사진과 PDF를 합쳐 ${MAX_PAGES}쪽까지 올릴 수 있어요.`);
      else setUploadError(e instanceof ApiError ? e.message : "올리지 못했어요. 다시 시도해 주세요");
      setUploading(false);
      if (atBottom) requestAnimationFrame(() => window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" }));
    }
  };

  const chip = (on: boolean) =>
    `tap flex-1 disabled:opacity-60 rounded-2xl px-2 py-3 text-center shadow-card ${on ? "bg-olive text-white" : "bg-white enabled:hover:bg-leaf-soft"}`;

  const moveButton = "tap rounded-xl bg-leaf-soft text-xl font-bold text-olive-ink enabled:hover:bg-olive-soft disabled:bg-cream disabled:text-ink-sub disabled:opacity-50";

  // 데모 회원은 사진 업로드가 막혀 있어요(403 DEMO_NOT_ALLOWED). 올리기 영역 대신 안내, 직접 입력은 그대로 (USER-014)
  if (me?.is_demo) {
    return (
      <div className="mx-auto max-w-[720px] px-4 pt-2 pb-6 lg:pt-16">
        <DemoKakaoNotice message="사진으로 등록하기는 카카오로 시작하면 쓸 수 있어요" onStart={startKakao} />
        <Link to="/register/manual" className="tap mt-6 block rounded-2xl bg-olive py-4 text-center text-lg font-bold text-white">
          직접 입력하기
        </Link>
      </div>
    );
  }

  return (
    <div className={`px-4 pt-2 ${uploadError ? "pb-60" : "pb-36"} lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] lg:gap-6 lg:pt-14 lg:pb-6`}>
      <div className="min-w-0">
        {/* 문서 종류 */}
        <h2 className="text-2xl font-black lg:leading-8">어떤 문서인가요?</h2>
        <div className="mt-4 flex gap-2 lg:mt-2">
          {DOC_TYPES.map((t) => (
            <button key={t.value} type="button" disabled={uploading} className={chip(docType === t.value)} aria-pressed={docType === t.value} onClick={() => {
              if (docType !== t.value) setUploadError("");
              setDocType(t.value);
            }}>
              <span className="flex items-center justify-center gap-2 text-lg font-bold [&>svg]:size-4">
                {docType === t.value && <DoneCheck />}
                {t.label}
              </span>
              <span className={docType === t.value ? "text-white" : "text-ink-sub"}>{t.hint}</span>
            </button>
          ))}
        </div>

        {/* 촬영 가이드 */}
        <section className="mt-4 flex items-center gap-2 rounded-3xl bg-olive-soft py-4 pr-4 pl-2 lg:pl-4">
          <img src={fairyCamera} alt="" className="w-20 shrink-0 xl:w-24" />
          <div className="flex flex-1 flex-col justify-center self-stretch rounded-2xl bg-white p-4 shadow-card">
            <h3 className="text-lg font-bold leading-tight text-olive-ink">이렇게 찍어 주세요</h3>
            <p className="mt-2 text-balance break-keep text-base leading-normal">평평한 곳에 문서를 똑바로 놓고, 그림자나 빛 반사 없이 글자가 모두 보이게 찍어 주세요.</p>
          </div>
        </section>
      </div>
      <div className="min-w-0">
        <h2 className="hidden text-2xl font-black lg:block lg:leading-8">문서 올리기</h2>
        {/* 올리기 */}
        <fieldset disabled={uploading} className="mt-4 grid min-w-0 gap-2 disabled:opacity-60 lg:mt-2">
          <button type="button" onClick={() => cameraInput.current?.click()} className="tap flex items-center justify-center gap-2 rounded-2xl bg-olive py-4 enabled:hover:bg-olive-ink text-lg font-bold text-white">
            <svg aria-hidden="true" className="size-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
              <path d="M4 6h3l2-3h6l2 3h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z" />
              <circle cx="12" cy="13" r="4" />
            </svg>
            카메라로 촬영하기
          </button>
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              addFiles(e.dataTransfer.files);
            }}
            className="tap rounded-2xl border-2 border-dashed border-olive-line bg-white p-4 text-center shadow-card enabled:hover:border-olive enabled:hover:bg-leaf-soft"
          >
            <span className="flex items-center justify-center gap-2 text-lg font-bold text-olive-ink">
              <svg aria-hidden="true" className="size-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round">
                <path d="M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6Zm0 4h18" />
              </svg>
              파일 선택하기
            </span>
            <span className="mt-1 block text-base break-keep text-ink-sub">
              <span className="hidden lg:inline">JPG · PNG · PDF&emsp;</span><span className="inline-block">여러 개 선택 가능</span><br />
              파일당 10MB, 전체 30MB까지<br />
              PDF 쪽수 포함, 전체 {MAX_PAGES}쪽까지
            </span>
          </button>
          <input
            ref={cameraInput}
            type="file"
            accept="image/*"
            capture="environment"
            hidden
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <input
            ref={fileInput}
            type="file"
            accept=".jpg,.jpeg,.png,.pdf"
            multiple
            hidden
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </fieldset>

        {rejected.length > 0 && (
          <div ref={rejectedRef} role="alert" className="mt-4 scroll-mt-16 scroll-mb-56 rounded-2xl bg-error-soft p-4 text-base lg:scroll-mb-40">
            <p className="font-bold text-error">파일 {rejected.length}개를 제외했어요</p>
            <ul className="mt-3 space-y-3">
              {rejected.map(({ name, reason }, i) => (
                <li key={i}>
                  <p className="font-semibold [overflow-wrap:anywhere]">{name}</p>
                  <p className="break-keep text-ink-sub">{reason}</p>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* 고른 파일 */}
        {files.length > 0 && (
          <section className="mt-6">
            <div className="flex flex-wrap items-center justify-between gap-x-2">
              <h3 className="text-lg font-bold text-olive-ink">고른 파일 {files.length}개</h3>
              <span className={`text-base tabular-nums ${overTotal ? "font-bold text-error" : "text-ink-sub"}`}>
                {overTotal ? `${formatSize(total - MAX_TOTAL)} 초과` : `${formatSize(total)} / ${formatSize(MAX_TOTAL)}`}
              </span>
            </div>
            <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface-muted">
              <div className={`h-full ${overTotal ? "bg-error" : "bg-olive"}`} style={{ width: `${Math.min(100, (total / MAX_TOTAL) * 100)}%` }} />
            </div>
            {overTotal && <p className="mt-2 rounded-2xl bg-error-soft p-4 text-base text-balance break-keep text-error">전체 용량이 30MB를 넘었어요. 파일을 빼 주세요.</p>}
            <ul className="mt-2 grid gap-2">
              {files.map((f, i) => (
                <li key={f.key} className="rounded-2xl bg-white p-4 shadow-card">
                  <div className="flex items-center gap-2">
                  <span className="grid size-7 flex-none place-items-center rounded-full bg-olive-soft font-bold text-olive-ink">{i + 1}</span>
                  <span className="min-w-0 flex-1 truncate font-semibold">{f.file.name}</span>
                  <span className="flex-none tabular-nums text-ink-sub">{formatSize(f.file.size)}</span>
                  </div>
                  <div className="mt-2 flex justify-end gap-2">
                  <button type="button" className={moveButton} disabled={uploading || i === 0} onClick={() => move(i, -1)} aria-label={`${i + 1}번 위로`}>
                    ↑
                  </button>
                  <button type="button" className={moveButton} disabled={uploading || i === files.length - 1} onClick={() => move(i, 1)} aria-label={`${i + 1}번 아래로`}>
                    ↓
                  </button>
                  <button type="button" disabled={uploading} className="tap rounded-xl bg-error-soft text-2xl text-error disabled:opacity-50" onClick={() => {
                    setUploadError("");
                    setFiles((cur) => cur.filter((x) => x.key !== f.key));
                  }} aria-label={`${i + 1}번 빼기`}>
                    ×
                  </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* 보안·삭제 안내 */}
        <p className="mt-4 text-base leading-relaxed break-keep text-ink-sub">
          주민번호·이름·면허번호·연락처는 가린 뒤에 읽어요. 원본 사진은 저장하면 바로 지우고, 저장하지 않으면 3시간 뒤에 자동으로 지워져요.
        </p>

        <div className="max-lg:app-bar bg-cream pt-4 max-lg:px-4 lg:sticky lg:bottom-0 pb-[max(16px,env(safe-area-inset-bottom))]">
          {uploadError && (
            <p role="alert" className="mb-2 rounded-xl bg-error-soft px-3 py-2 text-center text-base text-balance break-keep text-error [overflow-wrap:anywhere]">
              {uploadError}
            </p>
          )}
          {files.length === 0 && <p className="mb-2 text-center text-base text-ink-sub lg:hidden">JPG · PNG · PDF</p>}
          <button onClick={upload} disabled={!canUpload} className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold">
            {uploading ? "올리는 중…" : files.length ? `파일 ${files.length}개 올리고 읽기` : "파일을 골라 주세요"}
          </button>
          <Link to="/register/manual" className="tap flex items-center justify-center text-base font-bold text-olive-ink underline underline-offset-4">
            직접 입력하기
          </Link>
        </div>
      </div>
    </div>
  );
}
