import { useState } from "react";
import { useNavigate } from "react-router";
import { saveProfile, type ConsentType } from "@/shared/api/auth";
import { ApiError } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";
import { useAuth } from "@/app/providers/AuthProvider";
import { ageOn, dotDate, isValidDate, todayKST } from "@/shared/lib/date";
import wavingFairy from "@/shared/assets/fairy-wave.webp";
import { genderLabel } from "@/shared/lib/user";

// A-1-2 추가 정보 입력 + 약관 동의 (REQ-USER-002, 명세 4장 POST /users/me/profile)
// - 이름·생년월일·성별은 나중에 바꿀 수 없어서(REQ-USER-009) 저장 전에 한 번 더 보여 줍니다.
// - 만 14세 미만은 1차에서 가입을 막습니다(명세 4-9 13).

// 이용약관 전문. 의료 행위가 아니라는 안내(AGENTS.md 7장)를 제3조에 둡니다.
const TERMS = [
  "제1조 (목적)\n이 약관은 다올(이하 '서비스')을 이용하는 조건과 절차, 회원과 다올 팀의 권리·의무를 정해요.",
  "제2조 (서비스 내용)\n처방전 사진을 읽어 복약 시간표를 만들고, 처방에 맞는 복약·생활 습관 가이드와 복약 챗봇을 제공해요.",
  "제3조 (의료 행위가 아니에요)\n다올의 안내는 식약처 공공데이터 등 공개 자료를 바탕으로 한 참고 정보이고, 의사·약사의 진단·처방·복약지도를 대신하지 않아요. 약을 끊거나 양을 바꾸는 일은 꼭 의사·약사와 상의해 주세요. 몸이 갑자기 나빠지면 119에 전화하거나 가까운 응급실에 가 주세요.",
  "제4조 (인식 결과 확인)\n처방전 글자 인식은 틀릴 수 있어요. 저장하기 전에 약 이름·용량·복용법을 처방전과 직접 비교해 확인해 주세요. 다올은 회원이 확인한 내용으로만 시간표를 만들어요.",
  "제5조 (회원 가입)\n만 14세 이상이면 카카오 계정으로 가입할 수 있어요. 이름·생년월일·성별은 본인 정보로 적어 주세요. 이 세 가지는 가입한 뒤 바꿀 수 없어요.",
  "제6조 (회원이 지킬 일)\n다른 사람의 계정이나 처방전을 동의 없이 쓰지 않아요. 서비스를 망가뜨리거나 다른 회원을 방해하지 않아요.",
  "제7조 (서비스 변경·중단)\n다올은 교육 과정에서 만든 서비스라 점검이나 과정 종료로 바뀌거나 멈출 수 있어요. 미리 알 수 있으면 서비스 안에서 먼저 알려 드려요.",
  "제8조 (회원 탈퇴)\n언제든지 마이페이지에서 [회원탈퇴]를 누르고 확인창에서 [탈퇴하기]를 선택하면 탈퇴할 수 있어요. 탈퇴하면 다올과 카카오 계정의 연결이 끊기고 다올 계정이 즉시 비활성화돼요. 탈퇴 후 30일 동안은 같은 카카오 계정으로 다시 가입할 수 없어요. 30일이 지나면 개인정보, 건강 프로필, 처방·복약 기록, 챗봇 대화를 영구 삭제해요. 이후에는 새 회원으로 가입할 수 있어요.",
  "제9조 (책임의 한계)\n다올은 회원이 확인하지 않고 저장한 인식 결과나, 참고 정보인 안내(제3조)를 진단·처방으로 여겨 생긴 손해에는 책임지지 않아요. 다만 다올 팀의 고의나 중대한 잘못으로 생긴 손해는 예외예요.",
  "제10조 (개인정보 보호)\n개인정보와 건강정보는 '개인정보 수집·이용', '민감정보(건강정보) 수집·이용' 동의 내용과 개인정보 보호법에 따라 다뤄요.",
  "부칙\n이 약관은 2026년 12월 10일부터 적용해요.",
].join("\n\n");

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
  const [name, setName] = useState("");
  const [birth, setBirth] = useState("");
  const [gender, setGender] = useState<Gender | null>(null);
  const [agreed, setAgreed] = useState<Record<ConsentType, boolean>>({ terms: false, privacy: false, sensitive_health: false });
  const [viewing, setViewing] = useState<(typeof CONSENTS)[number] | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});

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
  const canSubmit = trimmed.length >= 1 && !nameError && birth && !birthError && gender && allAgreed && !saving;

  const toggleAll = () => {
    const v = !allAgreed;
    setAgreed({ terms: v, privacy: v, sensitive_health: v });
  };

  const submit = async () => {
    if (!canSubmit || !gender) return;
    setSaving(true);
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
        : await saveProfile(body);
      applyMe(saved);
      void navigate("/", { replace: true });
    } catch (e) {
      setConfirming(false);
      if (e instanceof ApiError && e.code === "PROFILE_ALREADY_COMPLETED") {
        void navigate("/", { replace: true });
      } else if (e instanceof ApiError && e.fields) {
        setServerErrors(e.fields);
      } else {
        alert(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
      }
    } finally {
      setSaving(false);
    }
  };

  const field = "tap w-full min-w-0 rounded-2xl border-[1.5px] border-olive-line bg-white px-4 text-lg tabular-nums outline-none focus:border-olive aria-invalid:border-error";
  const err = (msg?: string) => (msg ? <p role="alert" className="mt-2 break-keep text-error">{msg}</p> : null);

  return (
    <main className="mx-auto min-h-dvh max-w-[480px] px-4 pt-6 pb-32">
      <section className="rounded-3xl bg-white p-4 shadow-card">
        <header className="-mx-4 -mt-4 mb-4 flex items-center gap-4 rounded-t-3xl bg-olive-soft p-4 max-[359px]:gap-2">
          <img src={wavingFairy} alt="" className="w-16 shrink-0 max-[359px]:w-12" />
          <div>
            <h1 className="text-2xl font-extrabold text-olive-ink">처음 오셨네요</h1>
            <p className="mt-1 text-balance break-keep text-ink-sub">복약 안내에 필요한 정보를 알려 주세요.</p>
          </div>
        </header>

        <label className="block">
          <span className="mb-2 block font-bold">이름</span>
          <input className={field} aria-invalid={!!(nameError || serverErrors.name)} value={name} maxLength={20} autoComplete="name" onChange={(e) => setName(e.target.value)} placeholder="예: 김다올" />
          {err(nameError || serverErrors.name)}
        </label>

        <label className="mt-4 block">
          <span className="mb-2 block font-bold">생년월일</span>
          <input className={field} aria-invalid={!!(birthError || serverErrors.birth_date)} type="date" min="1900-01-01" max={today} value={birth} onChange={(e) => setBirth(e.target.value)} />
          {err(birthError || serverErrors.birth_date)}
        </label>

        <fieldset className="mt-4 min-w-0">
          <legend className="mb-2 font-bold">성별</legend>
          <div className="grid grid-cols-2 gap-2 rounded-[18px] bg-surface-muted p-1">
            {(["female", "male"] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setGender(g)}
                aria-pressed={gender === g}
                className="tap rounded-[15px] text-lg text-ink-sub aria-pressed:bg-olive aria-pressed:font-bold aria-pressed:text-white"
              >
                {genderLabel(g)}
              </button>
            ))}
          </div>
          {err(serverErrors.gender)}
        </fieldset>
      </section>
      <section className="mt-6 space-y-2 rounded-3xl bg-white p-4 shadow-card">
        <button type="button" aria-pressed={allAgreed} onClick={toggleAll} className="tap flex w-full items-center gap-2 rounded-2xl bg-leaf-soft px-2 text-left text-lg font-extrabold text-olive-ink">
          <Check on={allAgreed} /> 전체 동의
        </button>
        {CONSENTS.map((c) => (
          <div key={c.type} className="flex items-center gap-2">
            <button
              type="button"
              aria-pressed={agreed[c.type]}
              onClick={() => setAgreed((a) => ({ ...a, [c.type]: !a[c.type] }))}
              className="tap flex min-w-0 flex-1 items-center gap-2 pl-2 text-left text-balance break-keep"
            >
              <Check on={agreed[c.type]} />
              <span>
                {c.label} <span className="font-semibold text-sun-ink">(필수)</span>
              </span>
            </button>
            <button type="button" aria-label={`${c.label} 보기`} onClick={() => setViewing(c)} className="tap font-bold text-olive underline underline-offset-4">
              보기
            </button>
          </div>
        ))}
        {err(serverErrors.consents)}
      </section>

      <div className="app-bar bg-cream px-4 pt-4 pb-[max(16px,env(safe-area-inset-bottom))]">
        <button
          onClick={() => setConfirming(true)}
          disabled={!canSubmit}
          className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold"
        >
          시작하기
        </button>
      </div>

      {viewing && (
        <Modal title={viewing.label} onClose={() => setViewing(null)}>
          {/* 약관 전문이 화면보다 길어서 본문만 스크롤 */}
          <p className="min-h-0 max-h-[60dvh] overflow-y-auto overscroll-contain rounded-2xl bg-cream p-4 leading-7 whitespace-pre-wrap [overflow-wrap:anywhere]">{viewing.body}</p>
          <button onClick={() => setViewing(null)} className="tap mt-4 w-full shrink-0 rounded-2xl bg-olive py-2 text-lg font-bold text-white">
            확인
          </button>
        </Modal>
      )}

      {confirming && gender && (
        <Modal title="이대로 저장할까요?" onClose={() => setConfirming(false)}>
          <p className="rounded-2xl bg-whitegold-light px-4 py-2 leading-7 text-balance break-keep text-sun-ink">이름·생년월일·성별은 저장한 뒤에 바꿀 수 없어요.</p>
          <dl className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-2 text-lg tabular-nums [&>dd]:text-right [&>dd]:[overflow-wrap:anywhere]">
            <dt className="text-ink-sub">이름</dt>
            <dd className="font-bold">{trimmed}</dd>
            <dt className="text-ink-sub">생년월일</dt>
            <dd className="font-bold">{dotDate(birth)}</dd>
            <dt className="text-ink-sub">성별</dt>
            <dd className="font-bold">{genderLabel(gender)}</dd>
          </dl>
          <div className="mt-6 grid grid-cols-2 gap-2">
            <button onClick={() => setConfirming(false)} className="tap rounded-2xl bg-surface-muted py-2 text-lg font-bold">
              고칠래요
            </button>
            <button onClick={submit} disabled={saving} className="tap rounded-2xl olive-action py-2 text-lg font-bold">
              {saving ? "저장 중…" : "저장하기"}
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
      className={`flex h-7 w-7 flex-none items-center justify-center rounded-full border-2 text-lg font-bold text-white ${on ? "border-olive bg-olive" : "border-olive-line bg-white"}`}
    >
      {on ? "✓" : ""}
    </span>
  );
}

function Modal({ title, children, onClose }: { title: string; children: React.ReactNode; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-20 flex items-end justify-center bg-ink/40 sm:items-center" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} className="flex max-h-[95dvh] w-full max-w-[480px] flex-col overflow-y-auto rounded-t-3xl bg-white px-4 pt-6 pb-[max(24px,env(safe-area-inset-bottom))] sm:rounded-3xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-xl font-extrabold break-keep text-olive-ink">{title}</h2>
        {children}
      </div>
    </div>
  );
}
