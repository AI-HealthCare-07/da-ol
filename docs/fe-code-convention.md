# 프론트엔드 코드 컨벤션

> React 19 + Vite + TypeScript + Tailwind CSS v4 프론트(`frontend/`)에서 지키는 규칙입니다. 기준은 `CLAUDE.md`가 불러오는 [`AGENTS.md`](../AGENTS.md)와 [`frontend/README.md`](../frontend/README.md)이고, 이 문서는 코드 리뷰(사람·CodeRabbit)에서 바로 쓸 수 있게 모은 것입니다.
> 위 두 문서와 이 문서가 다르면 위 두 문서가 기준입니다.

## 1. 폴더 (FSD, Pages First)

1. 한 화면에서만 쓰는 코드는 `pages/화면이름/` 안에 둡니다. 화면 컴포넌트는 `ui/`, 그 화면 전용 API 호출은 `api/`.
2. 두 화면 이상에서 쓰게 되면 그때 `widgets/` → `features/` → `entities/` → `shared/` 중 맞는 층으로 꺼냅니다. 미리 빈 폴더를 만들지 않습니다.
3. **위 층은 아래 층만 가져옵니다.** `app` → `pages` → `widgets` → `features` → `entities` → `shared` 순서이고, 같은 층의 다른 슬라이스끼리는 가져오지 않습니다.
4. 다른 층에서 가져올 때는 `@/` 경로, 같은 슬라이스 안에서는 상대 경로(`./`, `../`)를 씁니다.
5. 다른 슬라이스는 입구(`index.ts`)로만 가져옵니다.
   ```ts
   import { DoseConditionPicker } from "@/features/prescription"; // O
   import DoseConditionPicker from "@/features/prescription/ui/DoseConditionPicker"; // X
   ```
6. 슬라이스 이름은 백엔드 기능 이름(`scan`, `prescription`, `guide`, `chat` 등)과 맞춥니다.

## 2. 이름

| 대상 | 규칙 | 예시 |
| --- | --- | --- |
| 컴포넌트·컴포넌트 파일 | PascalCase | `MedItemPage.tsx`, `DrugSearch.tsx` |
| 일반 TS 파일 | camelCase | `client.ts`, `healthProfile.ts` |
| 슬라이스 폴더 | kebab-case | `profile-setup/`, `register-manual/` |
| 변수·함수 | camelCase | `getPrescriptionItem`, `keepSummaryInView` |
| 상수 | UPPER_SNAKE_CASE | `HEADER_HEIGHT`, `INFO_SECTIONS` |
| 화면 컴포넌트 | `~Page` | `HomePage`, `GuideListPage` |

## 3. 코드 스타일

1. 컴포넌트는 `function` 선언으로 씁니다.
2. 객체 모양 타입은 `interface`를 먼저 쓰고, 합집합·튜플처럼 `interface`로 안 되는 것만 `type`을 씁니다.
3. TypeScript `strict`를 켜 두었습니다. `any` 대신 `unknown`을 받고 좁혀서 씁니다.
   ```ts
   .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "약 정보를 불러오지 못했어요"));
   ```
4. 타입만 가져올 때는 `type`을 붙입니다(`import { type PrescriptionItemDetail } from ...`).
5. 들여쓰기 2칸, 파일 끝 줄바꿈(`.editorconfig`). 따옴표는 큰따옴표.
6. 파일 맨 위에 화면 번호와 요구사항·명세 위치를 주석으로 적습니다. 예: `// C-2 약 상세 (REQ-MED-002, 명세 5장 GET /prescription-items/{prescription_item_id})`
7. 왜 그렇게 했는지가 코드만으로 안 보이면 한국어 주석으로 남깁니다.
8. `console.log`, 쓰지 않는 코드·import는 지우고 올립니다. `npm run build`(`tsc --noEmit` 포함)가 통과해야 합니다.

## 4. API 호출

1. API는 항상 `shared/api/client.ts`를 거쳐 상대 경로 `/api/v1/...`로 부릅니다. `fetch`를 화면에서 직접 쓰지 않습니다.
2. 액세스 토큰은 **메모리에만** 둡니다. `localStorage`·`sessionStorage`에 저장하지 않습니다.
3. 401 재발급은 `client.ts`가 한 번만(single-flight) 처리합니다. 화면에서 따로 재발급을 부르지 않습니다.
4. 에러 문구는 서버가 보낸 `message`를 그대로 보여 주고, 화면 처리는 `code`(`ApiError.code`)로 나눕니다. 입력 오류는 `fields`로 칸 옆에 보여 줍니다.
5. 백엔드 없이 확인할 때는 `VITE_USE_MOCK=true`. 가짜 데이터에도 **처방에 없는 약이나 지어낸 약 정보**를 넣지 않습니다.

## 5. 화면·접근성

1. 화면 번호(A~F)와 문구는 와이어프레임(`docs/planning/daol_wireframe.md`) 기준입니다.
2. 대표 사용자가 중장년·고령 환자라서 본문 글자는 16px 이상, 누를 수 있는 것은 최소 44×44(`tap` 클래스)입니다.
3. 모바일 360px 너비에서 깨지지 않게 만들고, 지원 브라우저는 크롬입니다.
4. 버튼은 `<button>`, 이동은 `<Link>`처럼 역할에 맞는 태그를 쓰고, 아이콘만 있는 버튼에는 `aria-label`을 붙입니다.
5. 불러오는 중·빈 목록·실패(다시 시도) 상태를 빠뜨리지 않습니다.

## 6. 의료 정보 안전

1. 화면 문구에 복용 중단·용량 변경 권유, 진단처럼 읽히는 표현을 넣지 않습니다.
2. 가이드 화면에는 출처와 면책 문구를 보여 줍니다.
3. 챗봇 화면은 응급 안내를 AI 답변보다 먼저 보여 줍니다.
4. 처방 인식 결과는 회원이 확인·수정한 뒤에만 저장 요청을 보냅니다.

## 7. 보안

1. `frontend/.env.local` 같은 `.env` 파일은 커밋하지 않습니다. 키 이름은 `frontend/.env.example`을 봅니다.
2. `dangerouslySetInnerHTML`은 쓰지 않습니다. 서버 글자도 React 기본 이스케이프로 그립니다.
3. 카카오 로그인 `state` 대조(`shared/lib/kakao.ts`)를 건너뛰지 않습니다.
