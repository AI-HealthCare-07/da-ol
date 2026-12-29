import { useLayoutEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getMe, saveProfile, type ConsentType } from "@/shared/api/auth";
import { ApiError } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { useAuth } from "@/app/providers/AuthProvider";
import { ageOn, dotDate, isValidDate, todayKST } from "@/shared/lib/date";
import wavingFairy from "@/shared/assets/fairy-wave.webp";
import { genderLabel } from "@/shared/lib/user";
import { TERMS } from "@/shared/config/terms";
import DoneCheck from "@/shared/ui/DoneCheck";
import BirthDateWheel from "./BirthDateWheel";

// A-1-2 추가 정보 입력 + 약관 동의 (REQ-USER-002, 명세 4장 POST /users/me/profile)
// - 이름·생년월일·성별은 나중에 바꿀 수 없어서(REQ-USER-009) 저장 전에 한 번 더 보여 줍니다.
// - 만 14세 미만은 1차에서 가입을 막습니다(명세 4-9 13).

// 국외 이전 안내. 개인정보 보호법 제28조의8 제2항 항목(받는 자·연락처, 나라, 항목, 목적, 시기·방법, 보유 기간, 거부 방법·효과) 순서
// - Anthropic: 처방 구조화(structurer), 가이드(medication_guide·lifestyle_guide의 build_user_content), 챗봇 답변
// - OpenAI: 챗봇 질문 임베딩(근거 검색)만. 챗봇 RAG 연결 전이라 아직 호출 코드 없음
// - AWS: 서버(EC2)·DB·처방전 원본(S3)이 시드니 리전(ARCHITECTURE D11)이라 해외 보관도 국외 이전으로 안내
// - 받는 곳의 보관 기간(2026-12-10 확인): Anthropic·OpenAI 모두 API 입력·출력 30일 뒤 삭제, 정책 위반·법적 의무 시 예외
//   Anthropic https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data
//   OpenAI https://developers.openai.com/api/docs/guides/your-data
// - 연락처(2026-12-10 확인): 각 회사 개인정보 처리방침. AWS는 https://aws.amazon.com/privacy/ 의 한국 문의 주소
const AWS_RECIPIENT = "Amazon Web Services, Inc.(미국 회사, 호주 시드니에 보관, aws-korea-privacy@amazon.com)";
const STOP_BY_WITHDRAWAL = "가입한 뒤 국외 이전을 중단하려면 마이페이지에서 [회원탈퇴]를 누르고 확인창에서 [탈퇴하기]를 선택해 주세요.";

const PRIVACY_OVERSEAS_TRANSFER = [
  "국외 이전",
  `· 받는 곳: ${AWS_RECIPIENT}`,
  "· 보내는 항목: 위 수집 항목 전부",
  "· 이용 목적: 서비스 서버·DB 운영(정보 보관)",
  "· 보내는 시기·방법: 가입할 때 암호화된 통신(HTTPS)으로 보내 저장해요",
  "· 받는 곳의 보관 기간: 다올 보관 기간과 같아요(탈퇴 후 30일)",
  `· 거부 방법: 이 항목에 동의하지 않으면 돼요. 다만 다올 서버가 호주에 있어서 가입할 수 없어요. ${STOP_BY_WITHDRAWAL}`,
].join("\n");

const SENSITIVE_OVERSEAS_TRANSFER = [
  "국외 이전",
  "· 받는 곳 ①: Anthropic, PBC(미국, privacy@anthropic.com)",
  "  - 보내는 항목: 이름 등을 가린 처방 글자, 처방 약 이름과 약 공공데이터 원문, 건강 프로필 중 안내에 필요한 항목(음주·기저질환 등), 이름 등을 가린 챗봇 질문",
  "  - 이용 목적: 인식한 처방 글자 정리, 가이드·챗봇 답변 만들기",
  "  - 보관 기간: 받은 내용을 최대 30일 보관한 뒤 지워요(법이나 이용 정책 위반 대응으로 더 오래 보관할 수 있어요)",
  "· 받는 곳 ②: OpenAI OpCo, LLC(미국, dsar@openai.com)",
  "  - 보내는 항목: 이름 등을 가린 챗봇 질문",
  "  - 이용 목적: 챗봇 답변의 근거 자료 찾기(챗봇 근거 검색을 연결한 뒤부터 보내요)",
  "  - 보관 기간: 받은 내용을 최대 30일 보관한 뒤 지워요(법이나 이용 정책 위반 대응으로 더 오래 보관할 수 있어요)",
  `· 받는 곳 ③: ${AWS_RECIPIENT}`,
  "  - 보내는 항목: 위 수집 항목 전부",
  "  - 이용 목적: 서비스 서버·DB·파일 저장소 운영(정보 보관)",
  "  - 보관 기간: 다올 보관 기간과 같아요(위 '보관 기간')",
  "· 보내는 시기·방법: ①·②는 처방 인식·가이드·챗봇을 쓸 때마다, ③은 정보를 저장할 때마다 암호화된 통신(HTTPS)으로 보내요",
  `· 거부 방법: 이 항목에 동의하지 않으면 돼요. 다만 처방 인식·가이드·챗봇을 쓸 수 없어서 가입할 수 없어요. ${STOP_BY_WITHDRAWAL}`,
].join("\n");

const CONSENTS: { type: ConsentType; label: string; body: string }[] = [
  { type: "terms", label: "서비스 이용약관", body: TERMS },
  {
    type: "privacy",
    label: "개인정보 수집·이용",
    body: [
      "수집 항목: 이름, 생년월일, 성별, 카카오 회원번호, 이메일(동의한 경우)",
      "이용 목적: 회원 식별, 복약 안내 제공",
      "처리 위탁: 서버·DB 운영은 Amazon Web Services(호주)에 맡겨요.",
      "보관 기간: 탈퇴 후 30일",
      "",
      PRIVACY_OVERSEAS_TRANSFER,
    ].join("\n"),
  },
  {
    type: "sensitive_health",
    label: "민감정보(건강정보) 수집·이용",
    body: [
      "수집 항목: 처방전 사진, 처방 정보, 복용 기록, 건강 프로필(기저질환 등), 챗봇 대화",
      "이용 목적: 복약 시간표·복약 안내·생활 습관 가이드·챗봇 답변 제공",
      "처리 위탁: 처방전 글자 인식은 네이버클라우드(CLOVA OCR, 국내)에서 해요. 인식한 글자 정리와 가이드·챗봇 답변은 이름 등을 가린 뒤 Anthropic·OpenAI(미국)에서 처리해요. 이 일에만 써요. 서버·DB·파일 저장은 Amazon Web Services(호주)에 맡겨요.",
      "보관 기간: 처방전 사진은 위치 정보 등 사진 속 정보를 지운 뒤 보관하고, 인식 결과 확인을 마치거나 3시간이 지나면 자동으로 지워요. 나머지는 탈퇴 후 30일",
      "",
      SENSITIVE_OVERSEAS_TRANSFER,
    ].join("\n"),
  },
];

type Gender = "male" | "female";

export default function ProfileSetupPage() {
  const navigate = useNavigate();
  const { applyMe, me } = useAuth();
  const page = useRef<HTMLElement>(null);
  const actionBar = useRef<HTMLDivElement>(null);
  const [name, setName] = useState("");
  const [birth, setBirth] = useState("");
  const [pickingBirth, setPickingBirth] = useState(false);
  const [gender, setGender] = useState<Gender | null>(null);
  const [agreed, setAgreed] = useState<Record<ConsentType, boolean>>({ terms: false, privacy: false, sensitive_health: false });
  const [viewing, setViewing] = useState<(typeof CONSENTS)[number] | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const saveButton = useRef<HTMLButtonElement>(null);
  const saveErrorText = useRef<HTMLParagraphElement>(null);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const focusPending = useRef(false);

  const clearServerError = (key: "name" | "birth_date" | "gender" | "consents") => {
    if (!serverErrors[key]) return;
    setServerErrors((errors) => {
      const next = { ...errors };
      delete next[key];
      return next;
    });
  };

  useLayoutEffect(() => {
    // 입력 중 오류가 사라질 때는 다음 항목으로 초점을 옮기지 않습니다.
    if (!focusPending.current || !actionBar.current) return;
    focusPending.current = false;
    // 확인 창이 닫힌 뒤 응답의 키 순서가 아닌 화면 순서로 첫 오류를 찾습니다.
    const first = page.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    const message = page.current?.querySelector('[role="alert"]');
    if (!first || !message) return;
    first.focus({ preventScroll: true });
    const top = first.getBoundingClientRect().top - 48;
    const bottom = message.getBoundingClientRect().bottom - actionBar.current.getBoundingClientRect().top + 12;
    if (top < 0) window.scrollBy(0, top);
    else if (bottom > 0) window.scrollBy(0, Math.min(top, bottom));
  }, [serverErrors]);

  const today = todayKST();
  const trimmed = name.trim();
  const nameError = name && (trimmed.length < 1 || trimmed.length > 20) ? "이름은 1~20자로 적어 주세요" : "";
  let birthError = "";
  if (birth) {
    // 서버 문구와 같게 나눕니다(명세 4장 birth_date 사유).
    if (!isValidDate(birth)) birthError = "생년월일을 다시 확인해 주세요";
    else if (birth < "1900-01-01") birthError = "1900년 1월 1일 이후 날짜를 입력해 주세요";
    else if (birth > today) birthError = "미래 날짜는 입력할 수 없어요";
    else if (ageOn(birth, today) < 14) birthError = "만 14세 이상만 가입할 수 있어요";
  }
  const allAgreed = CONSENTS.every((c) => agreed[c.type]);
  const remaining = [
    (!trimmed || nameError) && "이름",
    (!birth || birthError) && "생년월일",
    !gender && "성별",
    !allAgreed && "약관 동의",
  ].filter(Boolean);
  const canSubmit = remaining.length === 0 && !saving;

  const toggleAll = () => {
    clearServerError("consents");
    const v = !allAgreed;
    setAgreed({ terms: v, privacy: v, sensitive_health: v });
  };

  useLayoutEffect(() => {
    if (!saveError) return;
    saveButton.current?.focus({ preventScroll: true });
    saveErrorText.current?.scrollIntoView({ block: "nearest" });
  }, [saveError]);

  const closeConfirmation = () => {
    if (saving) return;
    setSaveError("");
    setConfirming(false);
  };

  const submit = async () => {
    if (!canSubmit || !gender) return;
    setSaving(true);
    setSaveError("");
    setServerErrors({});
    const body = {
      name: trimmed,
      birth_date: birth,
      gender,
      consents: CONSENTS.map((c) => ({ consent_type: c.type, agreed: true })),
    };
    try {
      const saved = USE_MOCK
        ? { ...me!, name: trimmed, birth_date: birth, gender, is_profile_completed: true }
        : await saveProfile(body).catch(async (error: unknown) => {
            if (!(error instanceof ApiError) || error.code !== "PROFILE_ALREADY_COMPLETED") throw error;
            // 다른 탭에서 먼저 가입한 경우 저장된 회원 정보로 화면 진입 조건을 갱신합니다.
            const current = await getMe();
            if (!current.is_profile_completed) throw error;
            return current;
          });
      applyMe(saved);
      void navigate("/", { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.fields && Object.keys(e.fields).length) {
        setConfirming(false);
        focusPending.current = true;
        setServerErrors(e.fields);
      } else {
        setSaveError(e instanceof ApiError ? e.message : "저장 여부를 확인하지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.");
      }
    } finally {
      setSaving(false);
    }
  };

  const field = "tap w-full min-w-0 rounded-2xl border-[1.5px] border-olive-line bg-white px-4 text-lg tabular-nums outline-none focus:border-olive aria-invalid:border-error";
  const nameMessage = nameError || serverErrors.name;
  const birthMessage = birthError || serverErrors.birth_date;
  const err = (id: string, msg?: string) => (msg ? <p id={id} role="alert" className="mt-2 break-keep text-error">{msg}</p> : null);

  return (
    <main
      ref={page}
      className="mx-auto flex min-h-dvh max-w-[480px] flex-col px-4 pt-4"
      onFocus={(e) => {
        if (!actionBar.current || !e.target.matches("section input, section button:focus-visible")) return;
        // 큰 글씨와 기기 하단 여백을 포함한 실제 버튼 줄 위로 초점 테두리까지 보이게 합니다.
        const { top, bottom } = e.target.getBoundingClientRect();
        const limit = actionBar.current.getBoundingClientRect().top - 8;
        if (bottom > limit) window.scrollBy(0, bottom - limit);
        else if (top < 8) window.scrollBy(0, top - 8);
      }}
    >
      <section className="rounded-3xl bg-white p-4 shadow-card">
        <header className="-mx-4 -mt-4 mb-4 flex items-center gap-4 rounded-t-3xl bg-olive-soft p-4 max-[359px]:gap-2">
          <img src={wavingFairy} alt="" className="w-16 shrink-0 max-[359px]:w-12" />
          <div>
            <h1 className="text-2xl font-extrabold text-olive-ink">처음 오셨네요</h1>
            <p className="mt-1 text-balance break-keep text-ink-sub">복약 안내에 필요한 정보를 알려 주세요.</p>
          </div>
        </header>

        <div>
          <label htmlFor="profile-name" className="mb-2 block font-bold">이름</label>
          <input
            id="profile-name"
            className={field}
            aria-invalid={!!nameMessage}
            aria-describedby={nameMessage ? "profile-name-error" : undefined}
            value={name}
            maxLength={20}
            autoComplete="name"
            onChange={(e) => {
              setName(e.target.value);
              clearServerError("name");
            }}
            placeholder="예: 김다올"
          />
          {err("profile-name-error", nameMessage)}
        </div>

        <div className="mt-4">
          <label htmlFor="profile-birth" className="mb-2 block font-bold">생년월일</label>
          <button
            id="profile-birth"
            type="button"
            className={`${field} text-left ${birth ? "" : "text-ink-sub"}`}
            aria-label={birth ? `생년월일 ${dotDate(birth)}` : "생년월일 선택"}
            aria-haspopup="dialog"
            aria-invalid={!!birthMessage}
            aria-describedby={birthMessage ? "profile-birth-error" : undefined}
            onClick={() => setPickingBirth(true)}
          >
            {birth ? dotDate(birth) : "생년월일 선택"}
          </button>
          {err("profile-birth-error", birthMessage)}
        </div>

        <fieldset className="mt-4 min-w-0">
          <legend className="mb-2 font-bold">성별</legend>
          <div className="grid grid-cols-2 gap-2 rounded-[18px] bg-surface-muted p-1">
            {(["female", "male"] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => {
                  if (gender !== g) clearServerError("gender");
                  setGender(g);
                }}
                aria-pressed={gender === g}
                aria-invalid={gender === g && !!serverErrors.gender}
                aria-describedby={gender === g && serverErrors.gender ? "profile-gender-error" : undefined}
                className="tap rounded-[15px] text-lg text-ink-sub aria-pressed:bg-olive aria-pressed:font-bold aria-pressed:text-white"
              >
                {genderLabel(g)}
              </button>
            ))}
          </div>
          {err("profile-gender-error", serverErrors.gender)}
        </fieldset>
      </section>
      <section className="mt-4 space-y-2 rounded-3xl bg-white p-4 shadow-card sm:space-y-[clamp(0px,20dvh-160px,8px)]">
        <button
          type="button"
          aria-pressed={allAgreed}
          aria-invalid={!!serverErrors.consents}
          aria-describedby={serverErrors.consents ? "profile-consents-error" : undefined}
          onClick={toggleAll}
          className="tap flex w-full items-center gap-2 rounded-2xl bg-leaf-soft px-2 text-left text-lg font-extrabold text-olive-ink"
        >
          <Check on={allAgreed} /> 전체 동의
        </button>
        {err("profile-consents-error", serverErrors.consents)}
        {CONSENTS.map((c) => (
          <div key={c.type} className="flex items-center gap-2">
            <button
              type="button"
              aria-pressed={agreed[c.type]}
              onClick={() => {
                setAgreed((a) => ({ ...a, [c.type]: !a[c.type] }));
                clearServerError("consents");
              }}
              className="tap flex min-w-0 flex-1 items-center gap-2 pl-2 text-left text-balance break-keep"
            >
              <Check on={agreed[c.type]} />
              <span>
                {c.label.split(" ").map((word) => (
                  <span key={word}><span className="whitespace-nowrap">{word}</span>{" "}</span>
                ))}
                <span className="whitespace-nowrap font-semibold text-sun-ink">(필수)</span>
              </span>
            </button>
            <button type="button" aria-label={`${c.label} 보기`} onClick={() => setViewing(c)} className="tap font-bold text-olive underline underline-offset-4">
              보기
            </button>
          </div>
        ))}
      </section>

      <div ref={actionBar} className="sticky bottom-0 -mx-4 mt-auto bg-cream px-4 pt-4 pb-[max(16px,env(safe-area-inset-bottom))]">
        <p id="profile-remaining" role="status" className="flex flex-wrap items-center justify-center gap-x-3 text-[15px] leading-6 text-ink-sub not-empty:mb-2">
          {remaining.length > 0 && (
            <>
              <strong className="text-olive-ink">남은 항목</strong>
              <span>{remaining.join(" · ")}</span>
            </>
          )}
        </p>
        <button
          onClick={() => setConfirming(true)}
          disabled={!canSubmit}
          aria-describedby={remaining.length ? "profile-remaining" : undefined}
          className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold"
        >
          시작하기
        </button>
      </div>

      {viewing && (
        <Modal title={viewing.label} onClose={() => setViewing(null)}>
          {/* 약관 전문이 화면보다 길어서 본문만 스크롤 */}
          <p tabIndex={0} className="min-h-0 max-h-[60dvh] overflow-y-auto overscroll-contain rounded-2xl bg-cream p-4 leading-7 whitespace-pre-wrap [overflow-wrap:anywhere] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-olive">{viewing.body}</p>
          <button onClick={() => setViewing(null)} className="tap mt-4 w-full shrink-0 rounded-2xl bg-olive py-2 text-lg font-bold text-white">
            확인
          </button>
        </Modal>
      )}

      {pickingBirth && (
        <Modal title="생년월일 선택" onClose={() => setPickingBirth(false)}>
          <BirthDateWheel
            birth={birth}
            today={today}
            onCancel={() => setPickingBirth(false)}
            onConfirm={(date) => {
              setBirth(date);
              clearServerError("birth_date");
              setPickingBirth(false);
            }}
          />
        </Modal>
      )}

      {confirming && gender && (
        <Modal title="이대로 저장할까요?" onClose={closeConfirmation}>
          <div
            tabIndex={0}
            className="min-h-0 overflow-y-auto overscroll-contain focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-olive"
          >
            <p className="rounded-2xl bg-whitegold-light px-4 py-2 leading-7 text-balance break-keep text-sun-ink">이름·생년월일·성별은 저장한 뒤에 바꿀 수 없어요.</p>
            <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-2 text-lg tabular-nums [@media(max-height:340px)]:mt-6 [@media(max-height:420px)]:leading-8 [&>dd]:text-right [&>dd]:[overflow-wrap:anywhere]">
              <dt className="text-ink-sub">이름</dt>
              <dd className="font-bold">{trimmed}</dd>
              <dt className="text-ink-sub">생년월일</dt>
              <dd className="font-bold">{dotDate(birth)}</dd>
              <dt className="text-ink-sub">성별</dt>
              <dd className="font-bold">{genderLabel(gender)}</dd>
            </dl>
            {saveError && (
              <p ref={saveErrorText} role="alert" className="mt-4 rounded-2xl bg-error-soft px-4 py-3 leading-6 text-balance break-keep text-error [overflow-wrap:anywhere]">
                {saveError}
              </p>
            )}
          </div>
          <div className="mt-6 grid shrink-0 grid-cols-2 gap-2 [@media(max-height:420px)]:mt-3">
            <button onClick={closeConfirmation} disabled={saving} className="tap rounded-2xl bg-surface-muted py-2 text-lg font-bold">
              고칠래요
            </button>
            <button ref={saveButton} onClick={submit} disabled={saving} className="tap rounded-2xl olive-action py-2 text-lg font-bold">
              {saving ? "저장 중…" : saveError ? "다시 시도" : "저장하기"}
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}

function Check({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden
      className={`flex size-[30px] flex-none items-center justify-center rounded-full border-2 text-white ${on ? "border-olive bg-olive" : "border-olive-line bg-white"}`}
    >
      <DoneCheck checked={on} />
    </span>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    heading.current?.focus({ preventScroll: true });
    return () => node.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      role="dialog"
      aria-label={title}
      className="fixed inset-0 m-0 size-full max-h-none max-w-none items-end justify-center overflow-hidden overscroll-contain bg-transparent text-ink backdrop:bg-ink/40 open:flex sm:items-center"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key !== "Tab") return;
        const items = e.currentTarget.querySelectorAll<HTMLElement>('button:enabled, [tabindex="0"]');
        const first = items[0];
        const last = items[items.length - 1];
        if (e.target === (e.shiftKey ? first : last) || (e.shiftKey && e.target === heading.current)) {
          e.preventDefault();
          (e.shiftKey ? last : first).focus();
        }
      }}
    >
      <div className="flex max-h-[95dvh] w-full max-w-[480px] flex-col overflow-y-auto rounded-t-3xl bg-white px-4 pt-6 pb-[max(24px,env(safe-area-inset-bottom))] sm:rounded-3xl">
        <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-extrabold break-keep text-olive-ink outline-none">{title}</h2>
        {children}
      </div>
    </dialog>
  );
}
