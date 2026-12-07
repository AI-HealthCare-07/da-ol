# OCR 처리 중 서버 메모리 측정 (#66)

> 작성: 이채민 · 측정일: 2026-12-03 · 기준: dev `041f15b` (가이드 생성 3-4: 박유정 · 2026-12-05 · dev `8781110`)
> 11/27 회의 안건 2에 따라, AI 워커 컨테이너를 둘지·uvicorn 프로세스 수·EC2 사양(t3.medium)을 12/9에 정하기 위한 숫자입니다. 결정은 12/9 회의에서 하고, 이 문서는 측정 결과와 제안까지 담습니다.

## 1. 한눈에 보기

| 상황 | FastAPI 컨테이너 메모리 | DB 컨테이너 |
| --- | --- | --- |
| 기본 상태 (uvicorn 프로세스 3개, 요청 없음) | 347~423 MiB | 97~101 MiB |
| 처방전 사진 1건 OCR | 최대 436 MiB | 최대 106 MiB |
| 처방전 사진 3건 동시 | 최대 466 MiB | 최대 126 MiB |
| A4 PDF 10쪽 3건 동시 | 최대 498 MiB | 최대 146 MiB |
| **가장 무거운 PDF 10쪽 3건 동시 (최악)** | **최대 811 MiB** (cgroup 최고값) | 최대 169 MiB |
| 복약 가이드 생성 3건 동시 (3-4, 다른 PC) | 최대 434 MiB | 최대 52 MiB |

- **OCR·LLM 단계는 메모리를 거의 쓰지 않습니다.** 외부 API(CLOVA·Claude) 응답을 기다리기만 해서, 사진 1건에 +15 MiB 정도입니다.
- **메모리를 쓰는 건 PDF를 페이지 이미지로 그리는 일**입니다. 이 일은 `POST /scans` 요청 안(백그라운드 작업 전)에서 일어납니다.
- 최악의 경우에도 FastAPI·DB를 합쳐 1GB 안쪽이라 **t3.medium(4GB)에 여유가 있습니다.**
- 가이드 생성 역시 Claude 응답 대기 위주로, 처방 3건 동시 처리 시 약 +5 MiB 수준입니다(3-4, 복약 가이드 기준).

## 2. 측정 방법

| 항목 | 내용 |
| --- | --- |
| 장소 | 로컬 PC (Windows 11, Docker Desktop, CPU 12개·Docker 메모리 7.6 GiB) |
| 서버 | dev `041f15b`로 `app/Dockerfile` 이미지를 새로 빌드. 배포와 같게 `--reload` 없이 `--workers 3`, 소스 마운트 없음 |
| 외부 API | 실제 CLOVA OCR + Claude 호출 (`ocr_done`까지 끝까지 실행) |
| 업로드 | 시드 회원 토큰으로 `POST /scans` → `GET /scans/{id}`를 1초마다 불러 끝날 때까지 기다림 |
| 기록 | `docker stats`(약 1.5초 간격), 컨테이너 안 프로세스별 RSS, 끝난 뒤 프로세스별 최고값(`VmHWM`)·컨테이너 최고값(`memory.peak`) |
| 스크립트 | [`scripts/memory/`](../scripts/memory/) — `compose.measure.yml`(측정용 compose 덮어쓰기), `sampler.py`(기록), `load_scans.py`(동시 업로드), `load_prescriptions.py` (동시 처방 입력, 3-4) |

넣은 파일 (모두 테스트 처방 가상 이미지로 만듦)

| 이름 | 만든 방법 | 크기 | 서버가 그리는 크기 |
| --- | --- | --- | --- |
| 처방전 사진 | `case07.png` 그대로 (469×312) | 79 KB | — |
| 휴대폰 사진 | `case07.png`를 3024×4032 JPG로 키움 | 0.9 MB | — |
| A4 PDF 10쪽 | case01~10을 A4 페이지에 한 장씩 | 1.7 MB | 쪽마다 1190×1684 |
| 가장 무거운 PDF 10쪽 | 페이지 크기를 3000×4000pt로 | 1.9 MB | 쪽마다 3000×4000 (그리기 상한 `MAX_RENDER_SIDE` 4000) |

측정 사이에 10초씩 쉬었고, 2차 측정 전에 컨테이너를 재시작해 최고값을 비웠습니다.

## 3. 결과

### 3-1. 1차 측정 (사진·A4 PDF)

| 구간 | 처리 시간 (업로드 / 전체) | FastAPI 최대 | DB 최대 |
| --- | --- | --- | --- |
| 기본 상태 30초 | — | 423 MiB | 98 MiB |
| 사진 1건 | 0.3s / 7.4s | 436 MiB | 106 MiB |
| 사진 3건 동시 | 0.1s / 4.1~6.2s | 442 MiB | 117 MiB |
| 휴대폰 사진 1건 | 0.0s / 5.1s | 446 MiB | 113 MiB |
| 휴대폰 사진 3건 동시 | 0.1s / 5.1~6.1s | 466 MiB | 126 MiB |
| A4 PDF 10쪽 1건 | 0.9s / 30.4s | 475 MiB | 146 MiB |
| A4 PDF 10쪽 3건 동시 | 0.9s / 29.3~29.4s | 498 MiB | 141 MiB |
| 끝난 뒤 30초 | — | 510 MiB | 180 MiB |

- uvicorn 프로세스별 최고값(`VmHWM`): 189 / 195 / 192 MiB. 컨테이너 최고값 748 MiB(파일 캐시 222 MiB 포함).

### 3-2. 2차 측정 (가장 무거운 PDF, 재시작 후)

| 구간 | 처리 시간 (업로드 / 전체) | FastAPI 최대 | FastAPI CPU 최대 | DB 최대 |
| --- | --- | --- | --- | --- |
| 기본 상태 15초 | — | 347 MiB | 1% | 101 MiB |
| 무거운 PDF 10쪽 1건 | 6.1s / 42.7s | 466 MiB | 100% | 123 MiB |
| 무거운 PDF 10쪽 3건 동시 | 12.5~13.2s / 49.2~53.1s | 737 MiB | 329% | 169 MiB |
| 끝난 뒤 15초 | — | 722 MiB | 1% | 169 MiB |

- uvicorn 프로세스별: 기본 133 MiB → 최고 304 / 262 / 262 MiB.
- 컨테이너 최고값(`memory.peak`) **811 MiB**, 끝난 뒤 실제 사용(anon) 718 MiB.
- 나머지 프로세스: uvicorn 관리 프로세스 31 MiB, `uv run` 21 MiB, multiprocessing 관리 12 MiB.

### 3-3. 눈여겨볼 점

1. **쓴 메모리가 돌아오지 않습니다.** 무거운 PDF를 처리한 프로세스는 끝난 뒤에도 250~280 MiB를 그대로 들고 있습니다(파이썬이 OS에 돌려주지 않음). 다음 처리 때 다시 쓰므로 계속 늘지는 않고, 처리한 것 중 가장 무거운 크기에서 멈춥니다. 그래서 **오래 켜 둔 서버는 기본 상태가 아니라 최고값 근처로 봐야 합니다**(3개 모두 최고면 약 1 GiB).
2. **PDF 그리기는 CPU를 많이 씁니다.** 무거운 PDF 3건 동시에 CPU 329%(3.3코어)를 썼고, 업로드 응답이 13초 걸렸습니다. t3.medium은 vCPU 2개라 더 오래 걸립니다. **EC2에서 두 가지를 확인해야 합니다.**
   - **업로드 응답 시간**: PDF 그리기는 `POST /scans` 요청 안에서 끝나야 응답이 나갑니다. nginx 설정에 대기 시간을 따로 적지 않아 기본값 60초가 걸려 있으니, 업로드 응답이 60초 안에 드는지 봅니다.
   - **읽기 제한(90초)**: 90초는 `processing_started_at`부터 셉니다. 이 값은 업로드 요청을 받은 시각(라우터의 `now`, PDF 그리기 전)이라 **PDF 그리기 + OCR·정리 시간이 모두 들어갑니다**. 10쪽이면 OCR·정리만 약 29초(A4)~37초(무거운 PDF)라, 그리기가 길어지면 90초에 가까워질 수 있습니다.
3. 실제 회원 사진은 프론트가 올리기 전에 크기를 줄이므로(D4) 보통은 1차 측정(사진·A4 PDF) 쪽에 가깝습니다.

### 3-4. 가이드 생성 측정 (12/5, 박유정)

| 항목 | 내용 |
| --- | --- |
| 장소 | 로컬 PC (macOS, Apple Silicon, Docker Desktop CPU 10개·메모리 7.7 GiB) |
| 서버 | dev `8781110`(#183 머지 뒤)로 이미지를 새로 빌드. 나머지는 2장과 같음 |
| 외부 API | 실제 Claude 호출 (처방 1건에 1번, 모두 4번) |
| 넣은 처방 | 시드 회원 토큰으로 `POST /prescriptions`(직접 입력, 약 5개) → `GET /prescriptions/{id}`를 1초마다 불러 복약 가이드가 끝날 때까지 기다림 |
| 약 | 노바스크정5·리피토정10·다이아벡스정500·자누비아정100·플라빅스정75 (허가정보 원문이 긴 만성질환 약이라 가이드 1건 중 무거운 경우) |

| 구간 | 처리 시간 (가이드 완성까지) | FastAPI 최대 | FastAPI CPU 최대 | DB 최대 |
| --- | --- | --- | --- | --- |
| 기본 상태 30초 | — | 429 MiB | 3% | 51 MiB |
| 처방 1건 | 13.2s | 430 MiB | 4% | 51 MiB |
| 처방 3건 동시 | 13.3~15.3s | 434 MiB | 5% | 52 MiB |
| 끝난 뒤 10초 | — | 434 MiB | 2% | 52 MiB |

- uvicorn 프로세스별 메모리: 기본 142 / 147 / 142 MiB → 측정 종료 후 144 / 148 / 146 MiB(프로세스당 +1~3 MiB 증가)
- 컨테이너 최고치(`memory.peak`) 477 MiB: 기록 구간 최대값(434 MiB)보다 높은 이유는 측정 시작 전 서버 기동 시점의 피크가 반영된 것으로 추정됩니다.
- 복약 가이드 4건 모두 `completed` 처리되었습니다. 생활습관 가이드는 미연동 상태라 즉시 `failed` 처리되므로 이번 측정 부하에 포함되지 않으며, 내용 검증 `verify_guide()`도 아직 연결 전입니다.

1. **가이드 생성 구간도 메모리 증가량이 적습니다.** OCR·LLM 단계와 마찬가지로 Claude 응답 대기 위주라, 3건 동시 처리 시에도 컨테이너 기준 약 +5 MiB(429 → 434 MiB) 수준입니다.
2. **3건 동시 요청 시에도 1건 처리와 소요 시간이 비슷합니다.** 동시 호출 제한(`LLM_MAX_CONCURRENCY` 4)이 uvicorn 프로세스별로 각각 적용되어, 3건 동시 요청에서는 대기 시간이 생기지 않았습니다. 한 프로세스에 4건을 초과해 몰리면 대기 시간이 30초 타임아웃(명세 7-1)에 포함되므로, 배포 후 부하 테스트에서 추가 확인하겠습니다(#183 리뷰).

## 4. t3.medium(4GB)에 올렸을 때 추정

| 항목 | 메모리 | 근거 |
| --- | --- | --- |
| FastAPI (프로세스 3개) | 0.5~1.0 GiB | 측정. 보통 500 MiB 안팎, 최악 811 MiB, 오래 켜 두면 최대 약 1 GiB |
| PostgreSQL | 0.2~0.3 GiB | 측정 최대 180 MiB + 데이터가 늘어날 여유 |
| 정리 작업(`cleanup`) | 약 0.15 GiB | **추정** — 앱을 불러오는 파이썬 프로세스 1개(uvicorn 프로세스 기본값 133 MiB와 비슷하다고 봄) |
| nginx | 0.01 GiB | 추정 |
| OS·Docker | 0.3~0.5 GiB | 추정 |
| **합계** | **약 1.2~2.0 GiB** | 4GB의 절반 이하 |

운영진 가이드 권장 범위(t3.micro~t3.medium) 중 t3.small(2GB)은 최악일 때 여유가 거의 없어 맞지 않습니다.

## 5. 재지 못한 것

- **생활습관 가이드·내용 검사·챗봇**(박유정): 3-4는 복약 가이드 생성만 측정했습니다. 생활습관 가이드와 `verify_guide()`가 연결되고, 챗봇 RAG 검색이 더해지면 같은 스크립트로 재측정 예정입니다. 임베딩 및 검색 결과가 메모리에 다량 저장되어 있을 경우 측정 결과가 달라질 수 있습니다.
- **EC2 실제 값**: 계정을 만든 뒤 vCPU 2개에서 업로드 응답이 nginx 60초 안에 드는지, PDF 10쪽이 그리기부터 OCR·정리까지 90초 안에 끝나는지(3-3의 2번), OS 메모리를 확인합니다.
- 3D 홈 화면은 프론트(브라우저) 메모리라 이 측정과 따로 봅니다(김설아).

## 6. 제안 (12/9 회의에서 확정)

| 정할 것 | 제안 | 이유 |
| --- | --- | --- |
| AI 워커 컨테이너 | **1차는 두지 않음** (D3 유지) | OCR·LLM 단계는 외부 API 대기라 메모리를 거의 안 씀(+15 MiB). 가이드 생성도 처방 3건 동시에 +5 MiB(3-4). 메모리를 쓰는 PDF 그리기는 `POST /scans` 요청 안에서 일어나서, 워커를 나눠도 API 서버에 그대로 남음. 최악에도 4GB 안에 여유 |
| uvicorn 프로세스 수 | **3 유지** | 프로세스당 기본 133 MiB, 최고 304 MiB라 3개여도 1 GiB 안쪽. 대부분 API 응답을 기다리는 비동기 작업이라 vCPU 2개에 3개도 무리 없음 |
| EC2 사양 | **t3.medium 유지** | 4장 합계 2 GiB 이하. t3.small(2GB)은 여유 부족 |

- 멘토님이 말한 "AI 작업이 API 서버 메모리를 차지해 같이 죽는" 상황은 숫자로는 나타나지 않았습니다. 발표에서는 "재 보고 나서 1차에는 분리하지 않기로 했다"를 근거로 쓸 수 있습니다.
- **다시 볼 때**: 가이드 생성 측정에서 메모리가 크게 늘 때, EC2에서 업로드 응답이 길어질 때(nginx 60초)·PDF 10쪽 처리가 90초에 가까울 때, 비동기 처리(NFR-002, 2차)를 만들 때.

## 7. 다시 재는 법

```bash
# 1) 측정용 이미지 빌드 후 uvicorn 3개로 띄우기 (.env에 DATA_ENCRYPTION_KEY가 없으면 임시 키를 넘김)
docker build -f app/Dockerfile -t daol-measure:app .
MEASURE_ENC_KEY=$(python -c "import base64,os;print(base64.b64encode(os.urandom(32)).decode())") \
  docker compose -p daol -f docker-compose.yml -f scripts/memory/compose.measure.yml up -d --no-deps fastapi

# 2) 시드 회원 토큰 (마지막 줄이 토큰)
uv run python scripts/issue_dev_token.py | tail -1 > /tmp/token.txt

# 3) 기록 시작(다른 터미널) → 업로드 → 기록 멈춤
python scripts/memory/sampler.py out/
uv run python scripts/memory/load_scans.py out/ concurrent3 /tmp/token.txt docs/test-prescriptions/case01.png docs/test-prescriptions/case04.png docs/test-prescriptions/case10.png
uv run python scripts/memory/load_prescriptions.py out/ guide3 /tmp/token.txt 3  # 가이드 생성(3-4)
touch out/stop

# 4) 프로세스별 최고값
docker exec fastapi-measure sh -c 'grep -H VmHWM /proc/[0-9]*/status; cat /sys/fs/cgroup/memory.peak'
```

- 이미 다른 프로젝트의 `fastapi` 컨테이너가 있으면 이름이 겹치므로 측정용은 `fastapi-measure`로 띄웁니다.
- `-p` 뒤 이름은 평소 `db` 컨테이너를 띄운 프로젝트 이름(따로 정하지 않았으면 레포 폴더 이름)과 같아야 합니다. 다르면 측정용 서버가 `db`를 찾지 못합니다(`Name or service not known`).
- 임시 키로 저장한 scan 행은 그 키가 없으면 읽을 수 없습니다. 측정용 로컬 DB에서만 쓰세요.
