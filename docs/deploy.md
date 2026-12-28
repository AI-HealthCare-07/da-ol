# 배포 가이드 — 다올(Da-Ol)

AWS EC2 한 대에 Docker Compose로 서비스를 띄우는 방법입니다. 처음 서버를 만들 때부터 HTTPS, 평소 배포, 롤백, 배포 뒤 확인까지 순서대로 적었습니다.

- 구조와 결정 이유는 [`ARCHITECTURE.md`](../ARCHITECTURE.md) D11(배포 방식·리전), 겪었던 문제는 [`troubleshooting.md`](troubleshooting.md) 10장을 봅니다.
- 운영진 배포 가이드: [Docker를 활용한 EC2 백엔드 서버 배포 가이드](https://legend-palm-1f1.notion.site/Docker-EC2-320caf5650aa8008a93dc32208722169)
- 지금 서버: 시드니 리전 EC2, 도메인 `daol.site`, 컨테이너 7개(db·fastapi·redis·worker·cleanup·nginx·certbot)

## 0. 한눈에 보기

| 상황 | 할 일 |
| --- | --- |
| 서버를 새로 만들 때 | 1장 → 2장 |
| 코드를 고쳐 다시 올릴 때 | 3장 |
| 방금 올린 버전에 문제가 있을 때 | 4장 |
| 배포가 잘 됐는지 볼 때 | 5장 |

배포는 개발자 맥에서 `scripts/deployment.sh`를 실행하는 수동 방식입니다. 스크립트가 하는 일은 이렇습니다.

1. 이미지 빌드(`linux/amd64`) → Docker Hub에 푸시
2. `envs/.prod.env` → 서버 `~/project/.env`, `infra/docker/docker-compose.prod.yml` → 서버 `~/project/docker-compose.yml`, nginx 설정 → 서버 `~/project/nginx/default.conf`로 복사
3. 서버에서 `docker compose pull` → `up -d` → `aerich upgrade`(마이그레이션) → 프롬프트 등록(`scripts/llm/register_prompts.py`) → `nginx -s reload` → 안 쓰는 이미지 지우기

> **윈도우에서는 `deployment.sh`를 실행하지 않습니다.** 스크립트의 `sed -i ''`가 맥 전용 문법이라 Git Bash·WSL에서는 이미지 푸시와 `.env` 복사까지만 하고 멈춥니다. 배포는 맥을 쓰는 팀원이 합니다. 서버에서 실행하는 명령(2장 2·3단계, 4장, 5장)은 윈도우 PowerShell의 `ssh`로 접속해서 똑같이 하면 됩니다.

## 1. 처음 서버 세팅

### 1-1. EC2·도메인

- 리전은 시드니입니다(D11). 인스턴스에 **탄력적 IP**를 붙이고, 도메인 A 레코드가 그 IP를 가리키게 합니다.
- 보안 그룹 인바운드는 **22(SSH)·80·443만** 엽니다. 22는 팀원 IP만 허용합니다.
- 비용 때문에 EC2·탄력적 IP·S3 말고는 새로 만들지 않습니다(NAT 게이트웨이·로드 밸런서·RDS는 켜 두기만 해도 하루 몇 달러, 12/9 회의).

### 1-2. 서버 준비

1. Docker Engine 설치: [Docker 공식 문서(Ubuntu)](https://docs.docker.com/engine/install/ubuntu/)의 `apt` 저장소 방식을 따릅니다(운영진 가이드 2장).
2. 팀원 SSH 키 등록: 팀원의 공개 키(`~/.ssh/id_ed25519.pub` 등)를 서버 `~/.ssh/authorized_keys`에 한 줄씩 추가합니다. 비밀 키는 주고받지 않습니다.
3. 배포 폴더 만들기 (스크립트가 `~/project/nginx/`로 설정을 복사함)
   ```bash
   mkdir -p ~/project/nginx
   ```

### 1-3. 맥 준비

- 레포 루트에 `envs/.prod.env`를 만듭니다(`cp envs/example.prod.env envs/.prod.env`). 값은 팀원에게 받고, 커밋하지 않습니다.
- Docker Hub 계정과 PAT(액세스 토큰)를 준비합니다. `.prod.env`의 `DOCKER_USER`·`DOCKER_REPOSITORY`가 이미지를 올릴 곳입니다.

## 2. 새 서버 첫 배포 (HTTPS 인증서 발급)

`deployment.sh`는 인증서가 이미 있다고 보고 https 설정을 올립니다. 새 서버에서는 아래 순서로 인증서를 먼저 만듭니다(12/9 첫 배포 때 한 방법).

**사전 조건**: 도메인 A 레코드가 EC2 탄력적 IP(Elastic IP)를 가리키고, 보안 그룹에서 80·443이 열려 있어야 합니다(Let's Encrypt가 80번으로 도메인을 확인). 1장을 끝낸 상태여야 합니다.

1. 맥에서 http로 먼저 배포: `./scripts/deployment.sh` → https 질문에 **1**
2. 서버에서 인증서 발급 (nginx가 80번에서 `/.well-known/acme-challenge/`를 내려 줌)
   ```bash
   cd ~/project
   docker compose run --rm --entrypoint certbot certbot certonly \
     --webroot -w /var/www/certbot -d daol.site \
     --email <이메일> --agree-tos --no-eff-email
   ```
3. `prod_https.conf`가 쓰는 두 파일 만들기 (webroot 방식은 이 두 파일을 만들지 않음)
   ```bash
   cat > options-ssl-nginx.conf <<'EOF'
   ssl_session_cache shared:le_nginx_SSL:10m;
   ssl_session_timeout 1440m;
   ssl_session_tickets off;
   ssl_protocols TLSv1.2 TLSv1.3;
   ssl_prefer_server_ciphers off;
   ssl_ciphers "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:DHE-RSA-AES128-GCM-SHA256:DHE-RSA-AES256-GCM-SHA384";
   EOF
   openssl dhparam -out ssl-dhparams.pem 2048
   docker compose cp options-ssl-nginx.conf nginx:/etc/letsencrypt/options-ssl-nginx.conf
   docker compose cp ssl-dhparams.pem nginx:/etc/letsencrypt/ssl-dhparams.pem
   ```
4. 맥에서 https로 다시 배포: `./scripts/deployment.sh` → https 질문에 **2**, 도메인 **daol.site** (스크립트가 `prod_https.conf`를 올리고 nginx를 reload함)
5. 확인: `https://daol.site/api/docs`가 열리고, 서버에서 `docker compose ps`를 했을 때 `auto-certbot`이 Up인지 봅니다(48시간마다 갱신 검사).
6. 둘러보기 원본 회원 만들기 (한 번만, REQ-USER-014). 공공데이터(`drugs`)가 들어 있고 worker·redis가 Up이어야 합니다.
   ```bash
   docker compose exec -T fastapi uv run --no-sync python -m app.jobs.demo_template
   ```
   마지막 로그에 `demo template ready`가 나오면 성공입니다. 약을 못 찾았거나 가이드가 실패하면 README의 "데모 원본 회원 만들기"를 봅니다. 이 단계를 안 하면 로그인 화면의 [로그인 없이 둘러보기]가 "지금은 둘러보기를 쓸 수 없어요"(503)가 됩니다.
   둘러보기를 열려면 맥의 `envs/.prod.env`에 `DEMO_ENABLED=true`(소문자)를 넣고, 3장대로 `APP_VERSION`·`WEB_VERSION`을 올린 뒤 `./scripts/deployment.sh`로 **백엔드와 프론트를 같이**(`1 2`) 배포합니다. 백엔드는 이 값으로 `POST /auth/demo`를 열고, 프론트는 빌드할 때 같은 값(`VITE_DEMO_ENABLED`)을 받아 로그인 화면에 [로그인 없이 둘러보기]를 보여 줍니다. 서버 `.env`만 바꾸면 버튼이 나오지 않습니다(12/23 배포, 프론트 v1.0.3에서 겪음). 끄려면 `false`로 바꿔 똑같이 배포하면 `POST /auth/demo`가 404가 되고 버튼도 사라집니다.

> `scripts/certbot.sh`는 템플릿에서 온 스크립트입니다. 두 파일을 받는 주소가 바뀌어서 지금은 그대로 쓰면 실패하니, 위 순서를 따르세요.

인증서는 `auto-certbot`이 갱신하지만, 갱신 뒤 nginx를 다시 읽게 하지는 않습니다. 지금 인증서 만료가 2027-03-09라 프로젝트 기간에는 문제없고, 계속 운영한다면 가끔 `docker compose exec nginx nginx -s reload`를 실행합니다(12/9 회의).

## 3. 평소 배포

1. 최신 `dev`(또는 배포할 커밋)를 받습니다.
2. **버전 올리기**: `envs/.prod.env`의 `APP_VERSION`(백엔드)·`WEB_VERSION`(프론트)을 새 값으로 바꿉니다(예: `v1.0.1` → `v1.0.2`).
   - 새로 생긴 값이 `.prod.env`에 있는지도 봅니다(`envs/example.prod.env`와 키 이름 비교). `KAKAO_ADMIN_KEY`가 없으면 회원탈퇴가 502가 되고(12/23에 겪음), `FRONTEND_BASE_URL`이 없으면 파트너 초대 링크가 `http://localhost:5173`으로 만들어집니다.
3. `./scripts/deployment.sh` 실행
   - 빌드할 이미지: `1`(fastapi, cleanup·worker 포함), `2`(프론트·nginx), 둘 다면 `1 2`
   - FastAPI 버전을 물으면 **2번에서 넣은 `APP_VERSION`과 같은 값**을 입력합니다.
   - https 질문에 **2**, 도메인 **daol.site**
4. 5장으로 확인합니다.
5. 가이드 프롬프트나 모델을 바꾼 배포라면, 둘러보기 원본 회원도 다시 만듭니다. 그래야 둘러보기에 새 가이드가 보입니다(다른 회원·이미 만든 데모 회원은 그대로).
   ```bash
   docker compose exec -T fastapi uv run --no-sync python -m app.jobs.demo_template --reset
   ```

**데모데이 한도 풀기 (12/29, REQ-USER-014)**: 이미지를 새로 만들지 않고 서버에서 값만 바꿉니다.

```bash
cd ~/project
grep -q '^DEMO_LIMITS_OFF=' .env \
  && sed -i 's/^DEMO_LIMITS_OFF=.*/DEMO_LIMITS_OFF=true/' .env \
  || echo 'DEMO_LIMITS_OFF=true' >> .env
docker compose up -d --force-recreate fastapi worker cleanup
docker compose exec -T nginx nginx -s reload          # fastapi 주소를 다시 읽음. 빠지면 502가 날 수 있음
docker compose exec fastapi printenv DEMO_LIMITS_OFF  # true가 나오면 정상
```

- 맥의 `envs/.prod.env`도 같은 날 `true`로 바꿉니다. 안 그러면 다음 배포 때 서버 `.env`를 덮어써 다시 꺼지고, 미리 바꾸면 그 전 배포에서 먼저 풀립니다.
- `restart`로는 새 값이 들어가지 않습니다. 같은 와이파이에서 데모 로그인을 6번 넘게 해도 429가 안 뜨면 풀린 것입니다.
- 행사 뒤에는 EC2를 내리므로 되돌리지 않습니다. 그대로 켜 둘 때는 ARCHITECTURE D12 "다시 볼 때"를 봅니다.

> ⚠️ **버전을 꼭 같이 바꾸세요.** 스크립트에 입력한 FastAPI 버전은 이미지 태그로만 쓰이고, 서버는 `.prod.env`의 `APP_VERSION` 태그로 이미지를 받습니다. `.prod.env`를 안 바꾸면 새 이미지를 올려도 서버는 예전 버전으로 뜹니다. 프론트는 스크립트가 `WEB_VERSION`을 그대로 써서 묻지 않습니다.

> 스크립트가 맥에서 `infra/nginx/prod_https.conf`(또는 `prod_http.conf`)의 `server_name`·인증서 경로를 실제 도메인으로 바꿔 둡니다. 이 변경은 커밋하지 말고 `git restore infra/nginx/`로 되돌립니다.

### 관리자 서버 로그 조회 권한 설정 (`ADMIN_USER_IDS`, REQ-NFR-010 확장)

`ADMIN_USER_IDS`가 비어 있으면 아무도 `/api/v1/admin/server-logs`와 `/admin/logs`를 볼 수 없습니다(fail-closed).

1. 권한을 줄 계정으로 먼저 로그인(추가 정보 입력 완료)한 뒤, 서버 `~/project`에서 `user_id`를 확인합니다.
   ```bash
   cd ~/project
   docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select id, nickname from users order by id;"'
   ```
   *(필요하면 `where nickname = '\''닉네임'\''`으로 좁혀서 조회)*
2. 서버 `~/project/.env`에 쉼표로 구분한 `user_id`를 넣고 `fastapi`만 다시 만든 뒤 nginx를 다시 읽습니다.
   ```bash
   cd ~/project
   grep -q '^ADMIN_USER_IDS=' .env \
     && sed -i 's/^ADMIN_USER_IDS=.*/ADMIN_USER_IDS=1,2/' .env \
     || echo 'ADMIN_USER_IDS=1,2' >> .env
   docker compose up -d --force-recreate fastapi
   docker compose exec -T nginx nginx -s reload          # fastapi 주소를 다시 읽음. 빠지면 502가 날 수 있음
   docker compose exec fastapi printenv ADMIN_USER_IDS  # 1,2가 나오면 정상
   ```
   - `1,2` 자리는 1단계에서 확인한 실제 `id`로 바꿉니다.
   - `restart`로는 새 `.env` 값이 들어가지 않습니다.
3. 맥의 `envs/.prod.env`에도 같은 `ADMIN_USER_IDS` 값을 넣습니다. 안 그러면 다음 배포 때 스크립트가 서버 `.env`를 덮어씁니다.
4. 확인: 허용 목록에 있는 계정으로 `https://daol.site/admin/logs`에 접속해 목록이 보이는지, 일반 계정에서는 `"관리자만 볼 수 있어요"`가 보이는지 확인합니다.

## 4. 롤백 (이전 버전으로 되돌리기)

이미지에 버전 태그가 있어서, 서버에서 태그만 바꿔 다시 띄우면 됩니다(REQ-NFR-007). 예: 백엔드를 `v1.0.1`로 되돌릴 때

```bash
cd ~/project
sed -i 's/^APP_VERSION=.*/APP_VERSION=v1.0.1/' .env && docker compose pull fastapi worker cleanup && docker compose up -d && docker compose exec -T nginx nginx -s reload
```

- 프론트는 `WEB_VERSION`과 `nginx`로 같은 방법을 씁니다.
- 배포 스크립트가 끝에 안 쓰는 이미지를 지워서(`docker image prune -af`) 서버에는 예전 이미지가 없습니다. 그래서 `pull`로 Docker Hub에서 다시 받습니다. Docker Hub의 예전 태그는 지우지 않습니다.
- 맥의 `envs/.prod.env`도 같은 값으로 되돌립니다. 안 그러면 다음 배포 때 스크립트가 서버 `.env`를 덮어씁니다.
- **마이그레이션은 되돌아가지 않습니다.** 되돌릴 버전 뒤에 DB 칸·테이블을 바꾼 배포가 있었다면, 예전 코드가 새 DB와 맞지 않을 수 있으니 팀과 먼저 확인합니다.
- **#313 이전 버전으로 되돌린 경우** 복약 가이드 모델 칸도 되돌립니다. 되돌리지 않으면 다음 `deployment.sh`가 프롬프트 등록(`register_prompts.py`)에서 멈춥니다. #313 이후 버전을 다시 배포하면 등록 스크립트가 Sonnet으로 맞춥니다.
  ```bash
  docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
  update prompt_versions set model = 'claude-haiku-5-5' where kind = 'guide_medication' and version = 'v2';
  SQL
  ```

## 5. 배포 뒤 확인

서버에 SSH로 접속해 `~/project`에서 실행합니다. 모두 읽기만 하는 명령입니다.

```bash
cd ~/project

# 1) 컨테이너 7개가 모두 Up인지, 이미지 태그가 맞는지
docker compose ps
docker compose images

# 2) 재시작이 반복되지 않는지 (restart=0이면 정상)
docker compose ps -q | xargs docker inspect --format '{{.Name}} restart={{.RestartCount}} started={{.State.StartedAt}}'

# 3) 적용 안 된 마이그레이션이 없는지 ("No available heads."면 정상)
docker compose exec -T fastapi uv run --no-sync aerich heads

# 4) 프롬프트가 등록됐는지 (비어 있으면 처방 인식·가이드가 실패함)
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select kind, version, model, created_at from prompt_versions order by id;"'

# 5) 챗봇 생활 지침 조각 (total이 1 이상이고 empty가 0이면 정상, empty는 키워드 검색용 낱말이 없는 조각 수)
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select count(*) as total, count(*) filter (where search_text is null) as empty from rag_chunks;"'

# 6) 둘러보기 원본 회원과 가이드 (4줄이 모두 completed·completed_with_replacements면 정상, 행이 없으면 2장 6단계)
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select g.guide_type, g.status from guides g join users u on u.id = g.user_id where u.kakao_id = '\''demo_template'\'' order by g.id;"'

# 7) 최근 에러 로그 (아무것도 안 나오면 정상)
docker compose logs --since 72h fastapi worker cleanup 2>&1 | grep -iE "error|traceback|exception" | tail -30
docker compose logs --tail 30 worker redis nginx certbot

# 8) S3 연결 (세 줄 모두 "S3 OK"면 정상, EC2 IAM 역할로 붙음)
for c in fastapi worker cleanup; do
  echo "== $c"
  docker compose exec -T $c uv run --no-sync python -c "
import os, boto3
s3 = boto3.client('s3', region_name=os.environ['AWS_REGION'])
s3.head_bucket(Bucket=os.environ['AWS_S3_BUCKET'])
print('S3 OK')
"
done

# 9) 밖으로 열린 포트 (80·443은 0.0.0.0·[::], 8000은 127.0.0.1만 나오고 5432·6379는 안 나오면 정상)
sudo ss -tlnp | grep -E ':(80|443|8000|5432|6379) '

# 10) .env 권한 (-rw------- ubuntu ubuntu면 정상, 아니면 chmod 600 ~/project/.env)
ls -l ~/project/.env

# 11) 도커 로그 크기 제한 (7개 모두 map[max-file:3 max-size:10m]이면 정상, map[]이면 제한 없음)
docker compose ps -q | xargs docker inspect --format '{{.Name}} {{.HostConfig.LogConfig}}'
```

- `started`는 UTC라 한국 시간은 9시간을 더합니다.
- 5)에서 `empty`가 0이 아니면 아래 명령으로 채웁니다(GUIDE-003). 채우지 않아도 에러 없이 임베딩 검색만 동작하므로 이 확인으로만 알 수 있습니다. OpenAI를 호출하지 않고 빈 조각만 채우며, 챗봇에는 최대 1분 뒤 반영됩니다. `total`이 0이면 근거 자료 적재부터 필요합니다(README의 "RAG 근거 자료").
  ```bash
  docker compose exec -T fastapi uv run --no-sync python -m app.jobs.fill_search_text
  ```
- 8)에서 `NoCredentialsError`가 나면 EC2에 IAM 역할이 붙어 있는지, 메타데이터 옵션의 IMDSv2 홉 제한이 2인지 봅니다(ARCHITECTURE D4). `403`이면 역할에 `s3:ListBucket` 권한이 없는 것입니다.
- 9)는 서버 안에서 본 것이고, 밖에서 보려면 AWS 콘솔 → 인스턴스 → 보안 탭의 인바운드 규칙이 22(팀원 IP)·80·443뿐인지 봅니다(1-1).
- 10)은 12/21 점검 때 644(다른 계정도 읽기 가능)여서 600으로 바꿨습니다. 이미 있는 파일에 `scp`로 덮어쓰면 권한이 유지됩니다.
- 11)의 제한은 compose의 `x-logging`으로 겁니다(12/21 점검 때 제한이 없어서 추가). 적용하는 배포에서는 설정이 바뀌어 컨테이너가 모두 다시 만들어지고 예전 로그도 같이 지워지니, 남길 로그가 있으면 배포 전에 저장해 둡니다.
- 2)에서 `worker`의 `restart`만 높으면 redis부터 봅니다. worker는 Redis에 못 붙으면 계속 재시작합니다(`docker compose logs --tail 30 redis worker`).
- 서버 메모리가 5분 평균 70%를 넘으면 메일이 옵니다(CloudWatch 알람, ARCHITECTURE D11). 메일을 받으면 `free -h`와 `docker stats --no-stream`으로 어느 컨테이너가 쓰는지 봅니다.
- 화면 확인: `https://daol.site`에서 카카오 로그인 → 홈이 뜨는지, `https://daol.site/api/docs`가 열리는지 봅니다. 로그아웃한 뒤 [로그인 없이 둘러보기] → 홈에 처방 2건(화원대학내과·구지속편한내과)이 보이는지도 봅니다.

## 6. 하지 말 것

- 탄력적 IP **'해제'** 금지: 주소가 바뀌어 도메인·인증서를 다시 맞춰야 합니다.
- 인스턴스 **'종료'** 금지: DB 데이터까지 지워집니다. 잠시 멈출 때는 '중지'를 씁니다.
- `.env`·`.prod.env`·SSH 비밀 키·인증서 비밀 키(`privkey.pem`)를 채팅·PR·레포에 올리지 않습니다.
- 서버 `~/project/` 파일을 손으로 고쳤다면 다음 배포 때 스크립트가 덮어씁니다. 고친 내용은 레포에도 반영합니다.
