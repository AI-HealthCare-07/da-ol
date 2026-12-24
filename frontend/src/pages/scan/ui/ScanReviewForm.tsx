import fairyGuide from "@/shared/assets/fairy-guide.webp";
import { Fragment, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { DoseConditionPicker, DrugSearch, type PickedDrug } from "@/features/prescription";
import { needsProfilePrompt, ProfilePrompt, useProfilePrompt } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { DOSE_TIMING_OPTIONS, DOSE_UNITS, doseAmountError, MEAL_OPTIONS, type DoseTiming, type Meal } from "@/shared/api/prescriptions";
import { useRoutineToday } from "@/shared/lib/useRoutineToday";
import {
  confirmScan,
  editScanDrugs,
  fetchPageImage,
  type ConfirmDrug,
  type ConfirmResult,
  type DocType,
  type DosePerTime,
  type PossiblyMissing,
  type ScanDone,
  type ScanDose,
  type ScanDrug,
} from "../api/scan";

// B-2 인식 결과 확인 (REQ-OCR-004·005, MED-008·009, 명세 6장, 와이어프레임 B-2)
// - 원본 이미지와 인식 결과를 같이 보여 주고, needs_check 칸은 노란색 + "확인이 필요해요"
// - 후보 약은 회원이 고르기 전에는 연결하지 않습니다(고르지 않으면 이름만 저장, 안내 정보 없음)
// - 먹는 약이 아닌 줄(is_oral: false)은 회색으로 두고 저장하지 않습니다
// - [확인 및 저장] 전에는 처방도 시간표도 만들지 않습니다(AGENTS 7장). 저장하면 홈으로,
//   고를 복용 조건이 남으면 이 화면에서 이어서 고른 뒤 홈으로
// - 빠진 약일 수 있는 줄(possibly_missing)은 목록 위 노란 배너로 알립니다(#121). 확정은 막지 않습니다
// - 매칭 없는 약은 B-1-3과 같은 약 검색으로 직접 고르고, [+ 약 추가하기]도 같은 검색으로 새 줄을 넣습니다
// - 회원이 추가한 줄([+ 약 추가하기]·빠진 약 [이 약 추가하기])의 1회 용량은 직접 입력과 같이 숫자 + 단위 버튼으로 받습니다(#203 후속)
//   빠진 약은 OCR이 용량을 못 읽은 줄이라, 기본값 1정을 그대로 저장하지 않게 회원이 손댈 때까지 노란색으로 확인을 받습니다(#233 리뷰)
// - 같은 약이 두 번 읽히면 합칠지 묻고(자동으로 합치지 않음), 용량이나 복용 시각만 다르면 처방전 확인 안내만 합니다
// - 문서 종류를 다시 고르면 고친 내용이 사라져서 먼저 묻습니다(명세 6장 PATCH ②)
// - [확인 및 저장] 전에 건강 프로필이 없으면 먼저 묻습니다(직접 입력과 같은 팝업)

interface Draft {
  key: number;
  src: ScanDrug;
  name: string;
  drugId: number | null;
  doseText: string; // OCR 줄의 1회 용량 글자
  added: boolean; // 회원이 추가한 줄. 용량을 doseText 대신 amount + unit으로 받음
  doseToCheck: boolean; // 추가한 줄의 기본 용량을 회원이 아직 확인하지 않음(노란색)
  amount: string;
  unit: string;
  times: number | null;
  days: string;
  asNeeded: boolean;
  doses: ScanDose[];
  startDate: string;
  removed: boolean;
}

const isAllowed = (t: ScanDose["timing"]): t is DoseTiming | null => t === null || DOSE_TIMING_OPTIONS.some((o) => o.value === t);

/** 서버가 만든 회원 추가 줄(_new_line): 원문 없음 + 용량 칸이 빈 채로 고친 상태. 새로고침해도 숫자 + 단위로 보여 주려고 씁니다(#233 리뷰) */
const isAddedLine = (d: ScanDrug) => d.raw_text === null && d.dose_per_time.edited === true && d.dose_per_time.text === "";

/** today: 처방전에 시작일이 없을 때 쓰는 기본값(회원 일과 기준 오늘) */
function toDraft(d: ScanDrug, today: string): Draft {
  return {
    key: d.line_no, // 서버 줄 번호. PATCH로 새 줄이 생겨도 겹치지 않음
    src: d,
    name: d.drug_name.value,
    drugId: d.match.status === "exact" ? d.match.drug_id : null,
    doseText: d.dose_per_time.text,
    added: isAddedLine(d),
    doseToCheck: isAddedLine(d), // 새로고침으로 다시 받은 추가한 줄은 어디서 넣었는지 몰라서 확인을 받음
    amount: "1", // 추가한 줄의 기본값(직접 입력과 같음)
    unit: "정",
    times: d.times_per_day.value,
    days: d.total_days.value == null ? "" : String(d.total_days.value),
    asNeeded: d.dosage.as_needed,
    doses: d.dosage.doses,
    startDate: d.dosage.cycle.start_date || today,
    removed: false,
  };
}

/** 횟수를 바꾸면 회차 수를 맞춥니다(서버 검사: 회차 수 = 1일 횟수). 늘어난 회차는 비워 두고 고르게 합니다.
 *  남는 회차는 객체를 그대로 둬서, 횟수만 바꿔도 '손대지 않은 회차'로 남게 합니다(offsetToSend, #192 리뷰) */
function resizeDoses(doses: ScanDose[], times: number | null): ScanDose[] {
  if (!times) return [];
  return Array.from({ length: times }, (_, i) => doses[i] ?? { dose_no: i + 1, meal: null, timing: null, offset_min: null }).map((d, i) => (d.dose_no === i + 1 ? d : { ...d, dose_no: i + 1 }));
}

const nonOral = (d: Draft) => d.src.is_oral === false;
const saved = (d: Draft) => !d.removed && !nonOral(d);
/** [이 페이지 제외]로 뺀 쪽에서 나온 줄. 회원이 추가한 줄은 page_no가 없어 빠지지 않습니다 */
const onExcludedPage = (d: Draft, pages: Set<number>) => d.src.page_no != null && pages.has(d.src.page_no);

// 같은 약 줄 찾기(REQ-OCR-004 비고, 와이어프레임 B-2 예외). 자동으로 합치지 않고 안내만 합니다.
// - 이름, 용량, 횟수, 일수, 복용 회차(끼니·식전후·분), 필요시 여부가 모두 같으면 뒤쪽 줄에 "두 번 읽혔어요"
// - 같은 약인데 용량만 다르면 해당 줄 모두에 "용량만 다르게"
// - 같은 약인데 복용 시각만 다르면(처방전에 아침 식후·취침 전처럼 나눠 적은 경우) 해당 줄 모두에 "복용 시각만 다르게".
//   합치면 한쪽 복용 시각이 사라지므로 합치기를 권하지 않습니다(#203 리뷰)
// - 둘 다 연결된 약이면 약 번호로, 하나라도 연결이 없으면 이름으로 비교합니다. OCR이 띄어쓰기를 다르게 읽을 수 있어 공백은 무시합니다
/** 화면에서 비교·저장하는 1회 용량 글자. 추가한 줄은 숫자 + 단위(예: "1정", "0.5정") */
const doseLabel = (d: Draft) => (d.added ? `${doseAmountError(d.amount) ? d.amount : Number(d.amount)}${d.unit}` : d.doseText.trim());
const nameKey = (d: Draft) => d.name.replace(/\s/g, "");
const sameDrug = (a: Draft, b: Draft) =>
  a.drugId !== null && b.drugId !== null ? a.drugId === b.drugId : nameKey(a) !== "" && nameKey(a) === nameKey(b);
const doseKey = (d: Draft) => JSON.stringify(d.doses.map((x) => [x.meal, x.timing, x.offset_min]));
const sameSchedule = (a: Draft, b: Draft) => a.asNeeded === b.asNeeded && doseKey(a) === doseKey(b);

function findSameDrugs(list: Draft[]) {
  const twice = new Set<number>(); // 앞에 똑같은 줄이 있는 줄의 key
  const doseDiff = new Set<number>(); // 같은 약인데 용량이 다른 줄의 key
  const timeDiff = new Set<number>(); // 같은 약인데 복용 시각만 다른 줄의 key
  list.forEach((d, i) => {
    for (const e of list.slice(0, i)) {
      if (!sameDrug(d, e)) continue;
      if (doseLabel(d) !== doseLabel(e)) {
        doseDiff.add(d.key);
        doseDiff.add(e.key);
      } else if (d.times === e.times && d.days === e.days) {
        if (sameSchedule(d, e)) {
          twice.add(d.key);
        } else {
          timeDiff.add(d.key);
          timeDiff.add(e.key);
        }
      }
    }
  });
  return { twice, doseDiff, timeDiff };
}

/** 식전·식후의 빈 분 칸을 30분으로 채웁니다(복용 조건 고르기·직접 입력과 같음).
 *  손대지 않은 회차이고 서버가 확인 필요(needs_confirm)로 보낸 줄은 받은 값 그대로: '식후 2시간'처럼 서버가 일부러 비워 둔 분을
 *  30으로 바꾸지 않습니다(저장 전 validate에서 막음). 확인 필요가 아닌데 분이 빈 줄은 #191 이전 사전(v2)의 '아침 식후'라 30으로 채웁니다(#192 리뷰). */
function offsetToSend(x: ScanDose, original: ScanDose | undefined, needsConfirm: boolean): number | null {
  if (x === original && needsConfirm) return x.offset_min;
  return x.timing === "before_meal" || x.timing === "after_meal" ? (x.offset_min ?? 30) : x.offset_min;
}

function validate(d: Draft): string[] {
  const e: string[] = [];
  if (!d.name.trim()) e.push("약 이름을 입력해 주세요");
  if (d.added) {
    if (doseAmountError(d.amount)) e.push(`1회 용량: ${doseAmountError(d.amount)}`);
  } else if (!d.doseText.trim()) e.push("용량을 입력해 주세요");
  if (d.times !== null && !(d.times >= 1 && d.times <= 4)) e.push("하루 복용 횟수는 1~4회로 골라 주세요");
  if (!d.asNeeded && d.times === null) e.push("하루 몇 번 먹는지 골라 주세요");
  const days = Number(d.days);
  if (d.days === "") e.push("총 복용 일수를 골라 주세요");
  else if (!/^\d+$/.test(d.days) || days < 1 || days > 365) e.push("총 복용 일수는 1~365일로 골라 주세요");
  if (!d.asNeeded && d.doses.some((x) => !isAllowed(x.timing))) e.push("복용 조건을 골라 주세요");
  // 손대지 않은 확인 필요 줄의 식전·식후 회차에 분이 비어 있으면('식후 2시간' 등 서버가 일부러 비워 둠) 저장 전에 막음. 버튼으로 고르는 칸이라 '골라 주세요'(REQ-NFR-016)
  if (!d.asNeeded && d.doses.some((x) => (x.timing === "before_meal" || x.timing === "after_meal") && offsetToSend(x, d.src.dosage.doses[x.dose_no - 1], d.src.dosage.needs_confirm) === null))
    e.push("몇 분인지 골라 주세요");
  return e;
}

function toConfirm(d: Draft): ConfirmDrug {
  const orig = d.src.dose_per_time;
  // 용량 글자를 고치면 숫자는 서버가 다시 읽으므로 글자만 보냅니다(ERD에는 dose_text만 저장)
  // 추가한 줄은 숫자 + 단위로 받아서 숫자도 같이 보냅니다(직접 입력과 같은 모양)
  const dose: DosePerTime = d.added
    ? { text: doseLabel(d), min: Number(d.amount), max: Number(d.amount), unit: d.unit, parsed: true }
    : d.doseText === orig.text
      ? { text: orig.text, min: orig.min, max: orig.max, unit: orig.unit, parsed: orig.parsed }
      : { text: d.doseText.trim(), min: null, max: null, unit: null, parsed: false };
  const touched = d.doses !== d.src.dosage.doses || d.asNeeded !== d.src.dosage.as_needed;
  return {
    line_no: d.src.line_no,
    drug_id: d.drugId,
    drug_name: d.name.trim(),
    raw_text: d.src.raw_text,
    dose_per_time: dose,
    times_per_day: d.times,
    total_days: Number(d.days),
    instruction_text: d.src.instruction_text,
    dosage: {
      parsed_by: touched ? "user" : d.src.dosage.parsed_by,
      as_needed: d.asNeeded,
      doses: d.asNeeded ? [] : d.doses.map((x) => ({ dose_no: x.dose_no, meal: x.timing === "bedtime" ? null : x.meal, timing: x.timing as DoseTiming | null, offset_min: offsetToSend(x, d.src.dosage.doses[x.dose_no - 1], d.src.dosage.needs_confirm) })),
      cycle: { type: "daily", start_date: d.startDate },
    },
  };
}

export default function ScanReviewForm({
  scanId,
  scan,
  onChangeDocType,
}: {
  scanId: number;
  scan: ScanDone;
  onChangeDocType: (docType: DocType) => void;
}) {
  const navigate = useNavigate();
  const [hospital, setHospital] = useState(scan.hospital_name.value ?? "");
  const [prescribedDate, setPrescribedDate] = useState(scan.prescribed_date.value ?? "");
  const today = useRoutineToday();
  const [drugs, setDrugs] = useState<Draft[]>(() => scan.drugs.map((d) => toDraft(d, today)));
  // 회원 일과를 받아 오늘이 바뀌면(경계 근처), 처방전에 시작일이 없어 기본값을 쓴 줄도 따라 바꿈
  const [defaultDay, setDefaultDay] = useState(today);
  if (defaultDay !== today) {
    setDefaultDay(today);
    setDrugs((list) => list.map((d) => (!d.src.dosage.cycle.start_date && d.startDate === defaultDay ? { ...d, startDate: today } : d)));
  }
  const [missing, setMissing] = useState<PossiblyMissing[]>(scan.possibly_missing ?? []);
  const [dismissed, setDismissed] = useState<Set<number>>(() => readDismissed(scanId));
  const [excludedPages, setExcludedPages] = useState<Set<number>>(() => readNumberSet(excludedKey(scanId))); // [이 페이지 제외]로 뺀 쪽 번호
  /** [이 페이지 제외]/[되돌리기]: 서버에 보내지 않고, [괜찮아요]처럼 새로고침해도 남게 sessionStorage에 기억 */
  const toggleExcluded = (pageNo: number) => {
    const next = new Set(excludedPages);
    if (!next.delete(pageNo)) next.add(pageNo);
    setExcludedPages(next);
    try {
      sessionStorage.setItem(excludedKey(scanId), JSON.stringify([...next]));
    } catch {
      /* 저장소를 못 쓰면 이번 화면에서만 기억 */
    }
  };
  const [adding, setAdding] = useState(false); // 약 한 줄을 서버에 추가하는 중
  const [picking, setPicking] = useState(false); // [+ 약 추가하기] 검색창이 열렸는지
  const pickRef = useRef<HTMLElement>(null); // [+ 약 추가하기] 검색 상자

  // 검색 상자가 열리면 헤더 바로 아래로 올려서, 아래 고정 버튼에 가리지 않고 검색 결과 자리가 보이게
  useEffect(() => {
    if (picking) pickRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [picking]);

  const [focusKey, setFocusKey] = useState<number | null>(null); // 새로 추가한 줄의 용량 칸으로 이동
  const [keepBoth, setKeepBoth] = useState<Set<number>>(() => new Set()); //[따로 둘게요]를 누른 줄

  useEffect(() => {
    if (focusKey === null) return;
    // key는 서버 줄 번호라 새 줄마다 달라서 null로 되돌리지 않아도 같은 칸으로 다시 이동하지 않음
    const el = document.getElementById(`dose-${focusKey}`);
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
    el?.focus({ preventScroll: true });
  }, [focusKey]);

  const shownMissing = missing.filter((m) => !dismissed.has(m.drug_id) && !excludedPages.has(m.page_no)); // 뺀 쪽의 알림도 숨김

  /** 약 한 줄 추가: 새 줄을 서버에 저장하고(명세 6장 PATCH, line_no 없이 보내면 새 줄), 응답에서 새 줄만 목록에 붙입니다
   * 화면에서 이미 고친 줄은 그대로 둡니다. 빠진 약 [이 약 추가하기]와 [+ 약 추가하기]가 같이 씁니다 */
  const addDrug = async (drugName: string, drugId: number | null, fromMissing = false): Promise<boolean> => {
    if (adding || saving) return false;
    setAdding(true);
    setFormError("");
    try {
      const res = await editScanDrugs(scanId, [{ drug_name: drugName, drug_id: drugId }]);
      const known = new Set(drugs.map((d) => d.key));
      // 회원이 고른 약이라 후보 상태여도 그 약으로 둡니다(명세 6-2: [이 약 추가하기]에 drug_id를 미리 채움)
      const added = res.drugs
        .filter((d) => !known.has(d.line_no))
        .map((d) => ({ ...toDraft(d, today), added: true, doseToCheck: fromMissing, name: d.drug_name.value || drugName, drugId: d.match.drug_id ?? drugId }));
      setDrugs((list) => [...list, ...added]);
      setMissing(res.possibly_missing ?? []); // 같은 약을 넣었으면 응답에서 알림이 빠짐
      if (added[0]) setFocusKey(added[0].key);
      return true;
    } catch (e) {
      setFormError(e instanceof ApiError ? e.message : "약을 추가하지 못했어요. 다시 시도해 주세요");
      return false;
    } finally {
      setAdding(false);
    }
  };

  // [+ 약 추가하기]에서 검색해 고른 약. 추가에 성공하면 검색창을 닫습니다
  const addPicked = async (p: PickedDrug) => {
    if (await addDrug(p.drug_name, p.drug_id)) setPicking(false);
  };

  /** [괜찮아요]: 서버에 보내지 않고 이 화면에서만 닫습니다. 새로고침해도 다시 뜨지 않게 sessionStorage에 기억 */
  const dismissMissing = (drugId: number) => {
    const next = new Set(dismissed).add(drugId);
    setDismissed(next);
    try {
      sessionStorage.setItem(dismissKey(scanId), JSON.stringify([...next]));
    } catch {
      /* 저장소를 못 쓰면 이번 화면에서만 닫힘 */
    }
  };
  const [saving, setSaving] = useState(false);
  const [serverErrors, setServerErrors] = useState<Record<number, string[]>>({}); // 키: Draft.key
  const [formError, setFormError] = useState("");
  // 확정 뒤에도 고를 복용 조건이 남으면 홈으로 가지 않고 이어서 고르기(명세 6장 확정 API 비고, 와이어프레임 B-2)
  const [toPick, setToPick] = useState<ConfirmResult["conditions_to_confirm"] | null>(null);
  // 고른 끼니가 회원 일과에서 먹지 않는 끼니라 시각을 못 정한 회차(응답 reason meal_skipped, 12/16 회의).
  // 말없이 목록에서 빼면 헷갈려서 그 자리에 안내를 남김. 키: condition_id, 값: 고른 끼니
  const [skipped, setSkipped] = useState<Record<number, Meal | null>>({});
  const [profileStep, setProfileStep, profileTrigger] = useProfilePrompt(); // 저장 전 건강 프로필 팝업
  const { me } = useAuth();

  const update = (key: number, patch: Partial<Draft>) => setDrugs((list) => list.map((d) => (d.key === key ? { ...d, ...patch } : d)));

  // 뺀 쪽의 줄은 확정·같은 약 안내·칸 검사·개수에서 모두 빠집니다(줄 값은 그대로 두어 되돌리면 돌아옴)
  const kept = (d: Draft) => saved(d) && !onExcludedPage(d, excludedPages);
  const toSave = drugs.filter(kept);
  const { twice, doseDiff, timeDiff } = findSameDrugs(toSave);
  const errors = Object.fromEntries(drugs.map((d) => [d.key, kept(d) ? validate(d) : []]));
  const firstBlocked = toSave.find((d) => errors[d.key].length > 0);
  const blockReason = toSave.length === 0 ? "저장할 약이 없어요" : firstBlocked ? `${firstBlocked.name || "이름 없는 약"}: ${errors[firstBlocked.key][0]}` : "";
  const canSave = !adding && !saving && !blockReason;

  /** [확인 및 저장]: 건강 프로필이 없으면 먼저 묻고, 있으면 바로 저장(직접 입력과 같음) */
  const onSaveClick = async() => {
    if (!canSave) return;
    if (await needsProfilePrompt()) {
      setProfileStep("ask");
      return;
    }
    await submit();
  }

  const submit = async () => {
    if (!canSave) return;
    setProfileStep(null);
    setSaving(true);
    setServerErrors({});
    setFormError("");
    try {
      const res = await confirmScan(scanId, {
        hospital_name: hospital.trim() || null,
        prescribed_date: prescribedDate || null,
        drugs: toSave.map(toConfirm),
      });
      if (res.conditions_to_confirm.length > 0) {
        setToPick(res.conditions_to_confirm);
        window.scrollTo({ top: 0 });
        return;
      }
      void navigate("/", { replace: true }); // 홈에서 약통 칸 + "가이드를 만들고 있어요"
    } catch (e) {
      if (e instanceof ApiError && e.code === "DOCUMENT_ALREADY_CONFIRMED") {
        void navigate("/meds", { replace: true });
        return;
      }
      if (e instanceof ApiError && e.code === "DOCUMENT_EXPIRED") {
        window.location.reload(); // 같은 주소에서 다시 조회하면 "파일이 삭제됐어요" 화면
        return;
      }
      if (e instanceof ApiError && e.fields) {
        // drugs[i].칸 → 보낸 순서(i)를 화면의 약으로 되돌립니다
        const byKey: Record<number, string[]> = {};
        const rest: string[] = [];
        for (const [path, msg] of Object.entries(e.fields)) {
          const m = /^drugs\[(\d+)\]/.exec(path);
          const target = m ? toSave[Number(m[1])] : undefined;
          if (target) (byKey[target.key] ??= []).push(msg);
          else rest.push(msg);
        }
        setServerErrors(byKey);
        setFormError(rest.join(" / ") || e.message);
      } else setFormError(e instanceof ApiError ? e.message : "저장하지 못했어요. 다시 시도해 주세요");
    } finally {
      setSaving(false);
    }
  };

  const field = `${base} w-full`;

  // 이어서 고르기: 회차마다 PATCH /dose-conditions. 처방 전체에서 남은 회차가 0이 되면 홈으로
  if (toPick) {
    const items = [...new Set(toPick.map((c) => c.prescription_item_id))];
    // 남은 회차가 모두 끼니 안내뿐이면 더 고를 게 없어서 [홈으로]를 보여 줌(안내를 읽을 틈 없이 바로 홈으로 가지 않게)
    const onlySkipped = toPick.length > 0 && toPick.every((c) => c.condition_id in skipped);
    return (
      <div className="px-4 pt-2 pb-6">
        <h2 className="text-xl font-bold">복용 조건을 골라 주세요</h2>
        <p className="mt-2 text-ink-sub">처방은 저장됐어요. 아래 약은 언제 먹는지 골라야 약통에 들어가요.</p>
        {items.map((itemId) => {
          const conds = toPick.filter((c) => c.prescription_item_id === itemId);
          return (
            <section key={itemId} className="mt-6 rounded-3xl bg-white p-4 shadow-card">
              <p className="font-bold">{conds[0].drug_name}</p>
              {conds.map((c) => (
                <div key={c.condition_id} className="mt-2">
                  <DoseConditionPicker
                    conditionId={c.condition_id}
                    reason={c.condition_id in skipped ? "meal_skipped" : c.reason}
                    skippedMeal={skipped[c.condition_id]}
                    label={`${c.dose_no}회차`}
                    onSaved={(r) => {
                      if (r.reason === "meal_skipped") setSkipped((s) => ({ ...s, [r.condition_id]: r.meal }));
                      else if (r.remaining_to_confirm === 0 && Object.keys(skipped).length === 0) void navigate("/", { replace: true });
                      else if (!r.needs_confirm) setToPick((list) => list && list.filter((x) => x.condition_id !== r.condition_id));
                    }}
                  />
                </div>
              ))}
            </section>
          );
        })}
        {onlySkipped && (
          <button type="button" className="tap mt-6 w-full rounded-xl bg-olive font-bold text-white" onClick={() => void navigate("/", { replace: true })}>
            홈으로
          </button>
        )}
      </div>
    );
  }

  return (
    <div className={`px-4 pt-2 lg:grid lg:grid-cols-[40%_minmax(0,1fr)] lg:items-start lg:gap-x-6 ${picking ? "pb-[75vh]" : "pb-36 lg:pb-0"}`}>
      <div className="mb-4 flex items-center gap-2 rounded-3xl bg-olive-soft p-4 pl-2 lg:col-span-2 lg:pl-4">
        <img src={fairyGuide} alt="" className="w-16 shrink-0 lg:w-14" />
        <div className="flex-1 rounded-2xl bg-white p-4 text-balance break-keep shadow-card">
          <p className="mb-2 text-lg font-bold text-olive-ink">원본과 비교해 주세요</p>
          약 이름과 복용량이 맞는지 확인하고, 다른 부분은 직접 고쳐 주세요.
        </div>
      </div>
      <div className="min-w-0 lg:sticky lg:top-16 lg:max-h-[calc(100dvh-80px)] lg:overflow-y-auto">
        <PageViewer scanId={scanId} pages={scan.pages.map((p) => p.page_no)} excluded={excludedPages} onToggleExclude={toggleExcluded} />
        <DocTypeRow docType={scan.doc_type ?? "prescription"} onChange={onChangeDocType} />

        {/* 기본 정보 */}
        <section className="mt-4 grid gap-4 rounded-3xl bg-white p-4 shadow-card">
          <label className={scan.hospital_name.needs_check ? "-mx-2 rounded-xl bg-whitegold-light p-2 ring-1 ring-inset ring-whitegold" : ""}>
            <span className="mb-2 block text-[17px] font-bold">병원(약국)명</span>
            <input className={field} value={hospital} onChange={(e) => setHospital(e.target.value)} />
            {scan.hospital_name.needs_check && <Check />}
          </label>
          <label className={scan.prescribed_date.needs_check ? "-mx-2 rounded-xl bg-whitegold-light p-2 ring-1 ring-inset ring-whitegold" : ""}>
            <span className="mb-2 block text-[17px] font-bold">처방(조제)일</span>
            <input className={field} type="date" value={prescribedDate} onChange={(e) => setPrescribedDate(e.target.value)} />
            {scan.prescribed_date.needs_check && <Check />}
          </label>
        </section>
      </div>
      <div className="min-w-0">
        <h2 className="mt-6 text-[22px] font-extrabold text-olive-ink lg:mt-0">읽은 약 {toSave.length}개</h2>
        {shownMissing.map((m) => (
          <MissingBanner key={m.drug_id} item={m} busy={adding} onAdd={() => void addDrug(m.drug_name, m.drug_id, true)} onDismiss={() => dismissMissing(m.drug_id)} />
        ))}
        {drugs
          .filter((d) => !d.removed && !onExcludedPage(d, excludedPages))
          .map((d) => (
            <Fragment key={d.key}>
              {twice.has(d.key) && !keepBoth.has(d.key) && (
                <TwiceBanner onMerge={() => update(d.key, { removed: true })} onKeep={() => setKeepBoth((s) => new Set(s).add(d.key))} />
              )}
              {doseDiff.has(d.key) && (
                <p className="mt-6 rounded-xl bg-whitegold-light px-4 py-4 text-base font-bold text-sun-ink">
                  같은 약이 용량만 다르게 여러 줄 있어요. 처방전을 확인해 주세요
                </p>
              )}
              {timeDiff.has(d.key) && (
                <p className="mt-6 rounded-xl bg-whitegold-light px-4 py-4 text-base font-bold text-sun-ink">
                  같은 약이 복용 시각만 다르게 여러 줄 있어요. 처방전을 확인해 주세요
                </p>
              )}
              <DrugCard draft={d} errors={[...errors[d.key], ...(serverErrors[d.key] ?? [])]} onChange={(p) => update(d.key, p)} />
            </Fragment>
          ))}

        {picking ? (
          <section ref={pickRef} className="mt-6 scroll-mt-16 rounded-3xl bg-white p-4 shadow-card">
            <p className="mb-2 font-bold">추가할 약을 찾아 주세요</p>
            <DrugSearch onPick={(p) => void addPicked(p)} />
            {adding && <p className="mt-2 text-base text-ink-sub">추가하는 중…</p>}
            <button type="button" className="tap mt-2 text-base text-ink-sub underline" onClick={() => setPicking(false)}>
              닫기
            </button>
          </section>
        ) : (
          <button
            type="button"
            onClick={() => setPicking(true)}
            className="tap mt-6 w-full rounded-2xl border-2 border-dashed border-olive-line bg-white py-4 text-lg font-bold text-olive-ink shadow-card hover:border-olive hover:bg-leaf-soft"
          >
            + 약 추가하기
          </button>
        )}

        <div className="max-lg:[@media(min-height:420px)]:app-bar bg-cream pt-4 max-lg:[@media(min-height:420px)]:px-4 lg:sticky lg:bottom-0 pb-[max(16px,env(safe-area-inset-bottom))]">
          {formError && <p className="mb-2 rounded-xl bg-error-soft p-2 text-center text-error">{formError}</p>}
          {blockReason && !saving && <p className="mb-2 text-center text-base text-ink-sub">{blockReason}</p>}
          <button ref={profileTrigger} onClick={() => void onSaveClick()} disabled={!canSave} className="tap w-full rounded-2xl olive-action py-4 text-lg font-bold">
            {saving ? "저장 중…" : `확인 및 저장 (${toSave.length}개)`}
          </button>
        </div>
      </div>
      <ProfilePrompt step={profileStep} onStep={setProfileStep} onContinue={() => void submit()} isFemale={me?.gender === "female"} />
    </div>
  );
}

const dismissKey = (scanId: number) => `scan:${scanId}:dismissed-missing`;
const excludedKey = (scanId: number) => `scan:${scanId}:excluded-pages`;

/** sessionStorage에 저장한 번호 묶음. 없거나 못 읽으면 빈 묶음 */
function readNumberSet(key: string): Set<number> {
  try {
    const raw = sessionStorage.getItem(key);
    return new Set(raw ? (JSON.parse(raw) as number[]) : []);
  } catch {
    return new Set();
  }
}

const readDismissed = (scanId: number) => readNumberSet(dismissKey(scanId));

// 문서 종류 다시 고르기(명세 6장 PATCH ②). OCR은 다시 하지 않고 정리만 다시 하며, 그동안 고친 값은 지워져서 먼저 묻습니다.
// 묻는 창은 브라우저 기본 창 대신 건강 프로필 팝업(ProfilePrompt)과 같은 모양의 앱 안 팝업입니다(#203 리뷰)
function DocTypeRow({ docType, onChange }: { docType: DocType; onChange: (d: DocType) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const label = (d: DocType) => (d === "pill_envelope" ? "약봉투" : "처방전");
  const other: DocType = docType === "pill_envelope" ? "prescription" : "pill_envelope";
  const targetLabel = other === "prescription" ? "처방전으로" : "약봉투로";

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-b-3xl border-t border-line bg-white px-4 py-2 shadow-card">
      <p className="text-base">
        읽은 문서: <span className="font-bold">{label(docType)}</span>
      </p>
      <button
        ref={trigger}
        type="button"
        onFocus={(event) => {
          if (window.innerHeight < 420) event.currentTarget.scrollIntoView({ block: "center" });
        }}
        onClick={() => { dialog.current?.showModal(); cancel.current?.focus(); }}
        className="tap text-base font-bold text-olive-ink"
      >
        {targetLabel} 다시 읽기
      </button>
      <dialog
        ref={dialog}
        aria-labelledby="rescan-title"
        onClose={() => {
          if (window.innerHeight < 420) trigger.current?.scrollIntoView({ block: "center" });
        }}
        className="mx-auto mt-auto mb-0 max-h-dvh w-full max-w-[480px] rounded-t-3xl bg-white text-ink backdrop:bg-black/40 sm:my-auto sm:rounded-3xl"
        onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}
      >
        <div className="px-4 py-6">
          <h2 id="rescan-title" className="text-xl font-bold">{targetLabel} 다시 읽을까요?</h2>
          <p className="mt-2 text-ink-sub">지금까지 고친 내용과 추가한 약은 사라져요.</p>
          <div className="mt-6 grid gap-2">
            <button
              type="button"
              onClick={() => {
                dialog.current?.close();
                onChange(other);
              }}
              className="tap rounded-xl bg-olive py-2 text-lg font-bold text-white"
            >
              다시 읽기
            </button>
            <button type="button" ref={cancel} onClick={() => dialog.current?.close()} className="tap rounded-xl bg-surface-muted py-2 text-lg font-bold">
              그대로 둘게요
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}

/** 빠진 약 알림 (명세 6-2 '빠진 약', 이슈 #121) */
function MissingBanner({ item, busy, onAdd, onDismiss }: { item: PossiblyMissing; busy: boolean; onAdd: () => void; onDismiss: () => void }) {
  return (
    <section className="mt-2 rounded-2xl border-[1.5px] border-sun bg-whitegold-light p-4" role="alert">
      <p className="font-bold text-sun-ink">빠진 약이 있을 수 있어요</p>
      <p className="mt-2 rounded-lg bg-white/70 px-4 py-2 text-base">
        원문 ({item.page_no}쪽): {item.raw_text}
      </p>
      <p className="mt-2 text-base [overflow-wrap:anywhere]">
        <span className="mr-2 text-ink-sub">추가할 약</span>
        <b>{item.item_name}</b>
      </p>
      <div className="mt-2 grid grid-cols-2 gap-2">
        <button type="button" onClick={onAdd} disabled={busy} className="tap rounded-xl olive-action py-2 font-bold">
          {busy ? "추가하는 중…" : "이 약 추가하기"}
        </button>
        <button type="button" onClick={onDismiss} disabled={busy} className="tap rounded-xl bg-surface-muted py-2 font-bold">
          괜찮아요
        </button>
      </div>
    </section>
  );
}

function TwiceBanner({ onMerge, onKeep }: { onMerge: () => void; onKeep: () => void }) {
  return (
    <div className="mt-6 rounded-2xl border-[1.5px] border-sun bg-whitegold-light p-4">
      <p className="font-bold">같은 약이 두 번 읽혔어요. 하나로 합칠까요?</p>
      <p className="mt-2 text-base text-ink-sub">아래 약이 위에 있는 약과 이름·용량·횟수·일수·복용 시각이 모두 같아요</p>
      <div className="mt-2 grid grid-cols-2 gap-2">
        <button type="button" onClick={onMerge} className="tap rounded-xl bg-olive font-bold text-white">
          하나로 합치기
        </button>
        <button type="button" onClick={onKeep} className="tap rounded-xl border-[1.5px] border-line bg-white">
          따로 둘게요
        </button>
      </div>
    </div>
  );
}

function Check({ text = "확인이 필요해요" }: { text?: string }) {
  return <p className="mt-2 text-base font-bold text-sun-ink">{text}</p>;
}

/** 원본 페이지. 인증 헤더가 필요해서 blob URL로 띄우고, 바뀌거나 나가면 URL을 풀어 줍니다 */
function PageViewer({
  scanId,
  pages,
  excluded,
  onToggleExclude,
}: {
  scanId: number;
  pages: number[];
  excluded: Set<number>;
  onToggleExclude: (pageNo: number) => void;
}) {
  const [open, setOpen] = useState(true);
  const [index, setIndex] = useState(0);
  const [retry, setRetry] = useState(0);
  // 불러온 결과를 어느 쪽(pageKey) 것인지와 묶어 둠. 쪽을 넘기면 키가 달라져 effect에서 비우지 않아도 "불러오는 중"이 보임
  const [loaded, setLoaded] = useState<{ pageKey: string; src: string | null; failed: boolean } | null>(null);
  const pageNo = pages[index];
  const pageKey = `${scanId}:${pageNo}:${retry}`;
  const src = loaded?.pageKey === pageKey ? loaded.src : null;
  const failed = loaded?.pageKey === pageKey && loaded.failed;
  const isExcluded = excluded.has(pageNo);

  useEffect(() => {
    if (!open || pageNo === undefined) return;
    const ctrl = new AbortController();
    let url: string | null = null;
    fetchPageImage(scanId, pageNo, ctrl.signal)
      .then((u) => {
        if (ctrl.signal.aborted) {
          URL.revokeObjectURL(u);
          return;
        }
        url = u;
        setLoaded({ pageKey, src: u, failed: false });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setLoaded({ pageKey, src: null, failed: true });
      });
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [scanId, pageNo, pageKey, open]);

  // 접으면 effect 정리에서 이미지 URL이 풀려서, 다시 펼칠 때 "불러오는 중"부터 보이게 결과도 비움
  const toggleOpen = () => {
    setOpen((v) => !v);
    setLoaded(null);
  };

  return (
    <section className="rounded-t-3xl bg-white px-4 py-2">
      <button type="button" className="tap flex w-full items-center justify-between text-lg font-bold text-olive-ink" onClick={toggleOpen} aria-expanded={open}>
        <span>올린 원본 {pages.length > 1 && `(${index + 1}/${pages.length})`}</span>
        <span className="text-base text-olive-ink">{open ? "접기 ▲" : "펼치기 ▼"}</span>
      </button>
      {open && (
        <div className="mt-2">
          <div className="relative flex min-h-40 items-center justify-center overflow-hidden rounded-xl bg-surface-muted">
            {src ? (
              <img
                src={src}
                alt={`${pageNo}쪽 원본`}
                className={`max-h-[50vh] w-full object-contain ${isExcluded ? "opacity-40" : ""}`}
                onError={() => setLoaded({ pageKey, src: null, failed: true })}
              />
            ) : failed ? (
              <div className={`flex flex-col items-center gap-3 px-2 pb-4 ${isExcluded ? "pt-12" : "pt-4"}`}>
                <p role="alert" className="text-center break-keep text-ink-sub">이미지를 불러올 수 없어요</p>
                <button type="button" className="tap rounded-xl bg-white px-4 font-bold text-olive-ink shadow-card hover:bg-leaf-soft" onClick={() => setRetry((n) => n + 1)}>
                  다시 불러오기
                </button>
              </div>
            ) : (
              <p role="status" className="text-ink-sub">불러오는 중…</p>
            )}
            {isExcluded && <p className="absolute left-2 top-2 rounded-lg bg-ink px-4 leading-7 text-base font-bold text-white">제외한 페이지</p>}
          </div>
          {pages.length > 1 && (
            <div className="mt-2 flex items-center justify-between gap-2">
              <button type="button" className="tap text-left font-bold text-olive disabled:opacity-40" disabled={index === 0} onClick={() => setIndex((i) => i - 1)}>
                ‹ 이전
              </button>
              {/* 2차 '이 페이지 제외'(REQ-OCR-001): 영수증·다른 처방전이 섞인 쪽의 약 줄을 한 번에 뺍니다. 1쪽짜리 문서엔 두지 않음 */}
              <button type="button" className="tap rounded-xl bg-cream px-2 text-ink-sub underline underline-offset-4" onClick={() => onToggleExclude(pageNo)}>
                {isExcluded ? "되돌리기" : "이 페이지 제외"}
              </button>
              <button type="button" className="tap text-right font-bold text-olive disabled:opacity-40" disabled={index === pages.length - 1} onClick={() => setIndex((i) => i + 1)}>
                다음 ›
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

const base = "tap min-w-0 rounded-xl border-[1.5px] border-olive-line bg-white px-2 text-lg tabular-nums focus:border-olive";
const chip = (on: boolean) => `tap rounded-xl border-[1.5px] px-1 font-semibold ${on ? "border-olive bg-olive text-white" : "border-olive-line bg-white hover:bg-leaf-soft"}`;

// 입력 최소화(REQ-NFR-016): 자주 쓰는 값은 버튼으로 고르고, 드문 값만 [직접 입력]으로 받습니다
// 28·56·84일: 만성질환 4주 단위 처방이 많아서 함께 둠
const DAY_PRESETS = [3, 5, 7, 14, 28, 30, 56, 60, 84, 90].map((n) => ({ value: n, label: `${n}일` }));
const OFFSET_PRESETS = [
  { value: 0, label: "바로" },
  { value: 30, label: "30분" },
  { value: 60, label: "1시간" },
  { value: 120, label: "2시간" },
];

/**
 * 값 버튼 + [직접 입력]. value가 버튼에 없는 값이면 직접 입력 칸을 펼친 채로 보여 줍니다.
 * value: 저장될 값(버튼 표시용), inputValue: 입력 칸에 그대로 보일 값(비우면 placeholder). 분 칸은 비우면 30분으로 저장돼서 둘이 다릅니다
 */
function PresetPicker({
  options,
  value,
  inputValue = value,
  placeholder,
  onChange,
  max,
  unit,
  ariaLabel,
}: {
  options: { value: number; label: string }[];
  value: number | null;
  inputValue?: number | null;
  placeholder?: string;
  onChange: (v: number | null) => void;
  max: number;
  unit: string;
  ariaLabel: string;
}) {
  const isPreset = value !== null && options.some((o) => o.value === value);
  const [custom, setCustom] = useState(value !== null && !isPreset);
  const open = custom || (value !== null && !isPreset);
  const inputRef = useRef<HTMLInputElement>(null);
  // 회원이 [직접 입력]을 눌렀을 때만 칸으로 옮겨 감(화면을 열 때 키패드가 뜨지 않게)
  const [focusTick, setFocusTick] = useState(0);
  useEffect(() => {
    if (focusTick > 0) inputRef.current?.focus();
  }, [focusTick]);
  const openCustom = () => {
    setCustom(true);
    setFocusTick((n) => n + 1);
  };
  return (
    <div role="group" aria-label={ariaLabel}>
      <div className={`grid gap-2 ${unit === "일" ? "grid-cols-5 max-[351px]:grid-cols-4" : "grid-cols-4 sm:grid-cols-[repeat(4,1fr)_1.5fr]"}`}>
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            className={`${chip(!open && value === o.value)} py-2`}
            aria-pressed={!open && value === o.value}
            onClick={() => {
              setCustom(false);
              onChange(o.value);
            }}
          >
            {o.label}
          </button>
        ))}
        <button type="button" className={`${chip(open)} col-span-full py-2 ${unit === "분" ? "sm:col-span-1" : ""}`} aria-pressed={open} onClick={openCustom}>
          직접 입력
        </button>
      </div>
      {open && (
        <div className="mt-2 flex items-center gap-2">
          <input
            className={`${base} w-24 flex-none text-center`}
            inputMode="numeric"
            ref={inputRef}
            value={inputValue ?? ""}
            placeholder={placeholder}
            onChange={(e) => {
              const v = e.target.value.replace(/\D/g, "");
              onChange(v === "" ? null : Math.min(max, Number(v)));
            }}
            aria-label={`${ariaLabel} 직접 입력`}
          />
          <span>{unit}</span>
        </div>
      )}
    </div>
  );
}

function DrugCard({ draft: d, errors, onChange }: { draft: Draft; errors: string[]; onChange: (p: Partial<Draft>) => void }) {
  const s = d.src;
  const yellow = (on: boolean) => (on ? "rounded-xl bg-whitegold-light p-2 ring-1 ring-inset ring-whitegold -mx-2" : "");
  const setDose = (i: number, patch: Partial<ScanDose>) => onChange({ doses: d.doses.map((x, j) => (j === i ? { ...x, ...patch } : x)) });

  if (nonOral(d)) {
    return (
      <section className="mt-6 rounded-2xl bg-surface-muted p-4 text-ink-sub">
        <p className="font-bold">{d.name}</p>
        {s.raw_text && <p className="mt-2 text-base">원문: {s.raw_text}</p>}
        <p className="mt-2 text-base">먹는 약이 아니라 등록되지 않아요</p>
      </section>
    );
  }

  return (
    <section className="mt-4 rounded-3xl bg-white p-4 shadow-card">
      <h3 className="-mx-4 -mt-4 mb-4 rounded-t-3xl bg-olive-soft p-4 text-xl font-extrabold text-olive-ink [overflow-wrap:anywhere]">
        {d.name.trim() || "약 이름을 확인해 주세요"}
      </h3>
      {/* 원문 줄 */}
      {s.raw_text && (
        <p className="rounded-xl bg-cream px-4 py-2 text-base text-ink-sub [overflow-wrap:anywhere]">
          원문{s.page_no ? ` (${s.page_no}쪽)` : ""}: {s.raw_text}
        </p>
      )}

      {/* 약 이름·매칭 */}
      <div className={`mt-2 ${yellow(s.drug_name.needs_check)}`}>
        <div className="flex items-center justify-between">
          <span className="font-bold">약 이름</span>
          <button type="button" onClick={() => onChange({ removed: true })} className="tap rounded-xl bg-error-soft px-4 font-bold text-error">
            삭제
          </button>
        </div>
        <input className={`${base} mt-2 w-full`} value={d.name} onChange={(e) => onChange({ name: e.target.value })} aria-label="약 이름" />
        {s.drug_name.needs_check && <Check />}
      </div>
      {s.is_oral === null && <p className="mt-2 text-base font-bold text-sun-ink">먹는 약이 맞나요? 아니면 삭제해 주세요</p>}
      {s.match.status === "candidates" && (
        <div className="mt-2 rounded-xl border-[1.5px] border-sun bg-whitegold-light p-4">
          <p className="font-bold">비슷한 약이 있어요. 맞는 약을 골라 주세요</p>
          <div className="mt-2 grid gap-2">
            {s.match.candidates.map((c) => (
              <button key={c.drug_id} type="button" className={`${chip(d.drugId === c.drug_id)} p-2 text-left [overflow-wrap:anywhere]`} aria-pressed={d.drugId === c.drug_id} onClick={() => onChange({ drugId: d.drugId === c.drug_id ? null : c.drug_id })}>
                {c.item_name}
                {c.company && <span className="text-base font-normal"> · {c.company}</span>}
              </button>
            ))}
          </div>
          {d.drugId === null && <p className="mt-2 text-base text-ink-sub">고르지 않으면 이름만 저장되고, 이 약은 안내 정보가 없어요</p>}
        </div>
      )}
      {s.match.status === "none" && <UnmatchedSearch draft={d} onChange={onChange} />}

      {/* 1회 용량: 추가한 줄은 숫자 + 단위 버튼(직접 입력과 같음), OCR 줄은 읽은 글자 그대로 고치기 */}
      {d.added ? (
        <div className={`mt-6 ${yellow(d.doseToCheck)}`}>
          <span className="mb-2 block text-[17px] font-bold">1회 용량</span>
          <div className="grid gap-2 sm:grid-cols-[6rem_1fr]">
            <input
              id={`dose-${d.key}`}
              className={`${base} w-full text-center`}
              inputMode="decimal"
              value={d.amount}
              onChange={(e) => onChange({ amount: e.target.value.trim(), doseToCheck: false })}
              aria-label="1회 용량"
            />
            <div className="grid grid-cols-5 gap-2 max-[351px]:grid-cols-3">
              {DOSE_UNITS.map((u) => (
                <button key={u} type="button" className={chip(d.unit === u)} aria-pressed={d.unit === u} onClick={() => onChange({ unit: u, doseToCheck: false })}>
                  {u}
                </button>
              ))}
            </div>
          </div>
          {d.doseToCheck && <Check text="처방전과 용량을 확인해 주세요" />}
        </div>
      ) : (
        <div className={`mt-6 ${yellow(s.dose_per_time.needs_check && d.doseText === s.dose_per_time.text)}`}>
          <span className="mb-2 block text-[17px] font-bold">1회 용량</span>
          <input id={`dose-${d.key}`} className={`${base} w-full`} value={d.doseText} onChange={(e) => onChange({ doseText: e.target.value })} placeholder="예: 1정, 0.5정, 5mL" aria-label="1회 용량" />
          {s.dose_per_time.needs_check && d.doseText === s.dose_per_time.text && <Check text={s.dose_per_time.parsed ? "확인이 필요해요" : "용량을 확인해 주세요"} />}
        </div>
      )}

      {/* 필요시 */}
      <label className="tap mt-6 flex items-center justify-between gap-2 rounded-2xl bg-cream p-4 has-checked:bg-olive-soft">
        <span className="font-bold">필요할 때만 먹는 약이에요</span>
        <input
          type="checkbox"
          className="size-6 shrink-0 accent-olive"
          checked={d.asNeeded}
          onChange={(e) => onChange({ asNeeded: e.target.checked, doses: e.target.checked ? [] : resizeDoses(s.dosage.doses, d.times) })}
        />
      </label>

      {/* 1일 횟수 */}
      <div className={`mt-6 ${yellow(s.times_per_day.needs_check && d.times === s.times_per_day.value)}`}>
        <span className="mb-2 block text-[17px] font-bold">{d.asNeeded ? "하루 최대 횟수" : "1일 복용 횟수"}</span>
        <div className="grid grid-cols-4 gap-2">
          {[1, 2, 3, 4].map((n) => (
            <button key={n} type="button" className={chip(d.times === n)} aria-pressed={d.times === n} onClick={() => onChange({ times: n, doses: d.asNeeded ? [] : resizeDoses(d.doses, n) })}>
              {n}회
            </button>
          ))}
        </div>
        {s.times_per_day.needs_check && d.times === s.times_per_day.value && <Check />}
      </div>

      {/* 복용 조건: 원문 문구 옆에 바뀐 조건 */}
      {!d.asNeeded && d.doses.length > 0 && (
        <div className={`mt-6 ${yellow(s.dosage.needs_confirm && d.doses === s.dosage.doses)}`}>
          <span className="mb-2 block text-[17px] font-bold">
            복용 조건
            {s.instruction_text && <span className="ml-2 text-base font-normal text-ink-sub">원문 '{s.instruction_text}'</span>}
          </span>
          {s.dosage.needs_confirm && d.doses === s.dosage.doses && <Check text="복용 조건을 확인해 주세요" />}
          {d.doses.map((dose, i) => (
            <div key={i} className="mt-2 rounded-2xl bg-cream p-4">
              <p className="mb-2 font-bold text-olive-ink">
                {i + 1}회차
                {dose.timing === null && " · 식전·식후·취침 전을 골라 주세요"}
                {dose.timing !== null && dose.timing !== "bedtime" && dose.meal === null && " · 끼니를 골라 주세요"}
              </p>
              {dose.timing !== "bedtime" && (
                <div className="mb-2 grid grid-cols-3 gap-2">
                  {MEAL_OPTIONS.map((m) => (
                    <button key={m.value} type="button" className={chip(dose.meal === m.value)} aria-pressed={dose.meal === m.value} onClick={() => setDose(i, { meal: m.value })}>
                      {m.label}
                    </button>
                  ))}
                </div>
              )}
              <div className="grid grid-cols-3 gap-2">
                {DOSE_TIMING_OPTIONS.map((t) => (
                  <button
                    key={t.value}
                    type="button"
                    className={chip(dose.timing === t.value)}
                    aria-pressed={dose.timing === t.value}
                    onClick={() => setDose(i, t.value === "bedtime" ? { timing: t.value, meal: null, offset_min: null } : { timing: t.value, offset_min: dose.offset_min ?? 30 })}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
              {dose.timing !== "bedtime" && (
                <div className="mt-2">
                  {/* 저장될 값을 그대로 보여 줌: 비면 30분으로 저장(offsetToSend). 손대지 않은 확인 필요 줄은 비운 채로 */}
                  <PresetPicker
                    options={OFFSET_PRESETS}
                    value={offsetToSend(dose, d.src.dosage.doses[i], d.src.dosage.needs_confirm)}
                    inputValue={dose.offset_min}
                    placeholder={dose === d.src.dosage.doses[i] && d.src.dosage.needs_confirm ? undefined : "30"}
                    onChange={(v) => setDose(i, { offset_min: v })}
                    max={120}
                    unit="분"
                    ariaLabel={`${i + 1}회차 몇 분`}
                  />
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* 기간 */}
      <label className="mt-6 block">
        <span className="mb-2 block text-[17px] font-bold">복용 시작일</span>
        <input className={`${base} w-full`} type="date" value={d.startDate} onChange={(e) => onChange({ startDate: e.target.value })} />
      </label>
      <div className={`mt-6 ${yellow(s.total_days.needs_check && d.days === String(s.total_days.value ?? ""))}`}>
        <span className="mb-2 block text-[17px] font-bold">총 복용 일수</span>
        <PresetPicker
          options={DAY_PRESETS}
          value={/^\d+$/.test(d.days) ? Number(d.days) : null}
          onChange={(v) => onChange({ days: v === null ? "" : String(v) })}
          max={365}
          unit="일"
          ariaLabel="총 복용 일수"
        />
        {s.total_days.needs_check && d.days === String(s.total_days.value ?? "") && <Check />}
      </div>

      {errors.length > 0 && (
        <ul className="mt-2 rounded-xl bg-error-soft p-4 text-base text-error">
          {errors.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

// 매칭 없는 약: B-1-3과 같은 약 검색으로 직접 고르기. 끝내 없으면 이름만 저장 (안내 정보 없음, REQ-OCR-005)
function UnmatchedSearch({ draft: d, onChange }: { draft: Draft; onChange: (p: Partial<Draft>) => void }) {
  const [open, setOpen] = useState(false);

  if (d.drugId !== null) {
    return (
      <div className="mt-2 flex items-center justify-between rounded-xl bg-leaf-soft px-4 py-2">
        <p className="text-base text-olive">검색한 약으로 연결했어요</p>
        <button
          type="button"
          className="tap text-base text-ink-sub underline"
          onClick={() => {
            onChange({ drugId: null, name: d.src.drug_name.value });
            setOpen(true);
          }}
        >
          다시 찾기
        </button>
      </div>
    );
  }

  return (
    <div className="mt-2 rounded-xl border-[1.5px] border-sun bg-whitegold-light p-4">
      <p className="text-base font-bold text-sun-ink">등록되지 않은 약품이에요</p>
      {open ? (
        <div className="mt-2">
          <DrugSearch
            onPick={(p) => {
              onChange({ drugId: p.drug_id, name: p.drug_name });
              setOpen(false);
            }}
          />
          <button type="button" className="tap mt-2 text-base text-ink-sub underline" onClick={() => setOpen(false)}>
            닫기
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="tap mt-2 w-full rounded-xl border-[1.5px] border-olive bg-white font-bold text-olive"
          onClick={() => setOpen(true)}
        >
          약 이름으로 찾아서 고르기
        </button>
      )}
      <p className="mt-2 text-base text-ink-sub">찾지 못하면 이름만 저장되고, 이 약은 안내 정보가 없어요</p>
    </div>
  );
}
